"""Projects, invitations with versioned terms, and the assignment guard."""
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import get_locked

from app.core import clock
from app.core.errors import Blocker, DomainError, conflict, not_found
from app.core.state import MEMBERSHIP
from app.integrations.ai import get_ai
from app.modules.assessments.models import AssessmentAttempt, AssessmentVersion
from app.modules.assessments.service import build_requirements
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile
from app.modules.notifications.service import notify, notify_ops
from app.modules.onboarding.service import readiness
from app.modules.outbox.service import enqueue
from app.modules.projects.models import Client, EngagementTerms, Project, ProjectAssessment, ProjectMembership
from app.modules.projects.schemas import BlockerOut, InviteIn, MembershipOut, ProjectIn, ProjectOut, StepStatus, TermsOut

ACTIVE = ("invited", "requirements_pending", "ready", "assigned")


def get_project(db: Session, project_id: uuid.UUID, lock: bool = False) -> Project:
    p = get_locked(db, Project, project_id) if lock else db.get(Project, project_id)
    if p is None:
        raise not_found("Project")
    return p


def _apply(db: Session, p: Project, body: ProjectIn) -> None:
    if body.client_name:
        client = db.scalar(select(Client).where(func.lower(Client.name) == body.client_name.strip().lower()))
        if client is None:
            client = Client(name=body.client_name.strip())
            db.add(client)
            db.flush()
        p.client_id = client.id
    else:
        p.client_id = None
    for f in ("name", "description", "capacity", "mandatory_skills", "preferred_skills", "domains",
              "min_years_experience", "default_rate", "weekly_hours", "start_date", "end_date"):
        setattr(p, f, getattr(body, f))
    p.currency = body.currency.upper()
    for vid in body.assessment_version_ids:
        if db.get(AssessmentVersion, vid) is None:
            raise not_found("Assessment version")
    p.assessments = [ProjectAssessment(assessment_version_id=v, position=i) for i, v in enumerate(dict.fromkeys(body.assessment_version_ids))]


def create_project(db: Session, body: ProjectIn, actor: User) -> Project:
    p = Project(status="open", created_by=actor.id)
    _apply(db, p, body)
    db.add(p)
    db.flush()
    enqueue(db, "project.changed", {"project_id": str(p.id)}, f"project:{p.id}:{clock.now().timestamp()}")
    audit.record(db, actor_id=actor.id, entity_type="project", entity_id=p.id, action="project_created")
    return p


def update_project(db: Session, p: Project, body: ProjectIn, actor: User) -> Project:
    _apply(db, p, body)
    enqueue(db, "project.changed", {"project_id": str(p.id)}, f"project:{p.id}:{clock.now().timestamp()}")
    audit.record(db, actor_id=actor.id, entity_type="project", entity_id=p.id, action="project_updated")
    return p


def set_project_status(db: Session, p: Project, status: str, actor: User) -> Project:
    if status not in ("open", "closed"):
        raise DomainError("invalid_status", "Status must be open or closed", 422)
    previous, p.status = p.status, status
    audit.record(db, actor_id=actor.id, entity_type="project", entity_id=p.id, action="project_status", from_state=previous, to_state=status)
    return p


def project_text(p: Project) -> str:
    return "\n".join([p.name, p.description, " ".join(p.mandatory_skills), " ".join(p.preferred_skills), " ".join(p.domains)])


def embed_project(db: Session, project_id: str) -> None:
    p = db.get(Project, project_id)
    if p is None:
        return
    ai = get_ai()
    p.embedding = ai.embed(project_text(p))
    p.embedding_model = ai.embedding_model_id


def _transition(db: Session, m: ProjectMembership, target: str, actor_id, reason: str | None = None) -> None:
    MEMBERSHIP.assert_can(m.status, target)
    previous, m.status = m.status, target
    audit.record(db, actor_id=actor_id, entity_type="membership", entity_id=m.id, expert_id=m.expert_id,
                 action="membership_status", from_state=previous, to_state=target, reason=reason,
                 meta={"project_id": str(m.project_id)})


def invite(db: Session, project: Project, body: InviteIn, actor: User, match_snapshot: dict | None = None) -> ProjectMembership:
    if project.status != "open":
        raise conflict("project_closed", "This project is not open")
    expert = db.get(ExpertProfile, body.expert_id)
    if expert is None:
        raise not_found("Expert")
    if expert.profile_confirmed_at is None:
        raise conflict("profile_incomplete", "This expert has not confirmed their profile")
    m = ProjectMembership(project_id=project.id, expert_id=expert.id, status="invited", invited_by=actor.id,
                          invited_at=clock.now(), match_snapshot=match_snapshot)
    m.terms = [EngagementTerms(version=1, role=body.role, rate=body.rate, currency=body.currency.upper(),
                               weekly_hours=body.weekly_hours, notes=body.notes)]
    db.add(m)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise conflict("already_invited", "This expert is already invited to or working on this project")
    build_requirements(db, expert.id, [a.assessment_version_id for a in project.assessments], membership_id=m.id)
    audit.record(db, actor_id=actor.id, entity_type="membership", entity_id=m.id, expert_id=expert.id, action="invited",
                 to_state="invited", meta={"project_id": str(project.id), "rate": str(body.rate)})
    notify(db, expert.user_id, "project_invite", f"Project invitation: {project.name}",
           "Review the terms and accept to continue.", "/expert/projects")
    return m


def respond(db: Session, expert: ExpertProfile, membership_id: uuid.UUID, accept: bool, actor: User) -> ProjectMembership:
    m = get_locked(db, ProjectMembership, membership_id)
    if m is None or m.expert_id != expert.id:
        raise not_found("Invitation")
    if m.status != "invited":
        raise conflict("not_invited", "This invitation has already been answered")
    if not accept:
        _transition(db, m, "declined", actor.id)
    else:
        m.current_terms.accepted_at = clock.now()
        reqs = _requirements(db, m)
        _transition(db, m, "ready" if all(r.status == "satisfied" for r in reqs) else "requirements_pending", actor.id)
    m.responded_at = clock.now()
    notify_ops(db, "invite_response", f"{expert.full_name} {'accepted' if accept else 'declined'} {m.project.name}", "", f"/ops/projects/{m.project_id}")
    return m


def _requirements(db: Session, m: ProjectMembership):
    from app.modules.assessments.models import AssessmentRequirement

    return db.scalars(select(AssessmentRequirement).where(AssessmentRequirement.membership_id == m.id).order_by(AssessmentRequirement.position)).all()


def refresh_membership(db: Session, membership_id: uuid.UUID) -> None:
    m = db.get(ProjectMembership, membership_id)
    reqs = _requirements(db, m)
    if m.status == "requirements_pending" and all(r.status == "satisfied" for r in reqs):
        _transition(db, m, "ready", None)
        notify_ops(db, "membership_ready", f"Ready to assign: {m.project.name}", "", f"/ops/projects/{m.project_id}")
    elif m.status == "ready" and not all(r.status == "satisfied" for r in reqs):
        _transition(db, m, "requirements_pending", None, "Project test result changed")


def assignment_blockers(db: Session, m: ProjectMembership, project: Project) -> list[Blocker]:
    blockers: list[Blocker] = []
    if project.status != "open":
        blockers.append(Blocker("project_closed", "Project is not open"))
    if m.status == "invited":
        blockers.append(Blocker("terms_not_accepted", "Expert has not accepted the project terms yet"))
    elif m.status in ("declined", "removed", "completed", "expired", "withdrawn"):
        blockers.append(Blocker("membership_inactive", f"Invitation is {m.status}"))
    elif m.status == "assigned":
        blockers.append(Blocker("already_assigned", "Expert is already assigned"))
    for r in _requirements(db, m):
        if r.status != "satisfied":
            blockers.append(Blocker("project_test_pending" if r.status == "pending" else "project_test_failed",
                                    f"Project test '{r.version.definition.name}' {'not passed yet' if r.status == 'pending' else 'failed'}"))
    blockers.extend(readiness(db, m.expert_id).blockers)
    assigned = db.scalar(select(func.count()).where(ProjectMembership.project_id == project.id, ProjectMembership.status == "assigned")) or 0
    if m.status != "assigned" and assigned >= project.capacity:
        blockers.append(Blocker("capacity_full", f"Project is at capacity ({assigned}/{project.capacity})"))
    return blockers


def assign(db: Session, membership_id: uuid.UUID, actor: User) -> ProjectMembership:
    m = db.get(ProjectMembership, membership_id)
    if m is None:
        raise not_found("Membership")
    # Lock the project row: concurrent assignments serialise here, so capacity can't be exceeded.
    project = get_project(db, m.project_id, lock=True)
    m = get_locked(db, ProjectMembership, m.id)
    blockers = assignment_blockers(db, m, project)
    if blockers:
        raise conflict("assignment_blocked", "This expert can't be assigned yet", blockers)
    _transition(db, m, "assigned", actor.id)
    m.assigned_at = clock.now()
    expert = db.get(ExpertProfile, m.expert_id)
    notify(db, expert.user_id, "assigned", f"You're on the team: {project.name}", "Your project is now active.", "/expert/projects")
    return m


def end_membership(db: Session, membership_id: uuid.UUID, action: str, reason: str | None, rating: int | None, actor: User) -> ProjectMembership:
    m = get_locked(db, ProjectMembership, membership_id)
    if m is None:
        raise not_found("Membership")
    if action == "remove" and not (reason and reason.strip()):
        raise DomainError("reason_required", "Give a reason for removing this expert", 422)
    target = "removed" if action == "remove" else "completed"
    _transition(db, m, target, actor.id, reason)
    m.ended_at, m.end_reason = clock.now(), reason
    if target == "completed":
        m.ops_rating = rating
    expert = db.get(ExpertProfile, m.expert_id)
    notify(db, expert.user_id, "membership_ended", f"{m.project.name}: {'removed from project' if target == 'removed' else 'project completed'}",
           "", "/expert/projects")
    return m


def to_membership_out(db: Session, m: ProjectMembership, include_blockers: bool = True) -> MembershipOut:
    expert = db.get(ExpertProfile, m.expert_id)
    steps = []
    for r in _requirements(db, m):
        score = db.scalar(select(AssessmentAttempt.final_score).where(AssessmentAttempt.id == r.satisfying_attempt_id)) if r.satisfying_attempt_id else None
        steps.append(StepStatus(requirement_id=r.id, name=r.version.definition.name, status=r.status, carried_over=r.carried_over, score=score))
    t = m.current_terms
    blockers = assignment_blockers(db, m, m.project) if include_blockers and m.status in ("invited", "requirements_pending", "ready") else []
    return MembershipOut(
        id=m.id, project_id=m.project_id, project_name=m.project.name, client_name=m.project.client.name if m.project.client else None,
        expert_id=m.expert_id, expert_name=expert.full_name, status=m.status, invited_at=m.invited_at, assigned_at=m.assigned_at,
        ended_at=m.ended_at, end_reason=m.end_reason,
        terms=TermsOut.model_validate(t, from_attributes=True) if t else None,
        steps=steps, blockers=[BlockerOut(code=b.code, message=b.message) for b in blockers],
    )


def to_project_out(db: Session, p: Project, with_members: bool = False) -> ProjectOut:
    assigned = db.scalar(select(func.count()).where(ProjectMembership.project_id == p.id, ProjectMembership.status == "assigned")) or 0
    members = []
    if with_members:
        rows = db.scalars(select(ProjectMembership).where(ProjectMembership.project_id == p.id).order_by(ProjectMembership.created_at)).all()
        members = [to_membership_out(db, m) for m in rows]
    assessments = []
    for pa in p.assessments:
        v = db.get(AssessmentVersion, pa.assessment_version_id)
        assessments.append({"version_id": str(v.id), "name": v.definition.name, "version": v.version})
    return ProjectOut(
        id=p.id, name=p.name, client_name=p.client.name if p.client else None, description=p.description, status=p.status,
        capacity=p.capacity, assigned_count=assigned, mandatory_skills=p.mandatory_skills, preferred_skills=p.preferred_skills,
        domains=p.domains, min_years_experience=p.min_years_experience, default_rate=p.default_rate, currency=p.currency,
        weekly_hours=p.weekly_hours, start_date=p.start_date, end_date=p.end_date, assessments=assessments, memberships=members,
    )
