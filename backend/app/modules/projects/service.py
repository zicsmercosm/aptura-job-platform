"""Projects, invitations with versioned terms, and the assignment guard."""
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import get_locked

from app.core import clock
from app.core.errors import Blocker, DomainError, conflict, not_found
from app.core.state import MEMBERSHIP
from app.integrations.ai import get_embedder
from app.modules.assessments.models import AssessmentAttempt, AssessmentVersion
from app.modules.assessments.service import build_requirements, valid_pass
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts.cv import content_hash
from app.modules.experts.models import ExpertProfile
from app.modules.notifications.service import notify, notify_ops
from app.modules.onboarding.service import readiness
from app.modules.outbox.service import enqueue
from app.modules.projects.models import Client, EngagementTerms, Project, ProjectAssessment, ProjectMembership
from app.modules.intelligence.eligibility import evaluate
from app.modules.projects.schemas import BlockerOut, InviteIn, OverrideIn, MembershipOut, ProjectIn, ProjectOut, StepStatus, TermsOut

ACTIVE = ("invited", "requirements_pending", "ready", "assigned")


def get_project(db: Session, project_id: uuid.UUID, lock: bool = False, key_share_ok: bool = False) -> Project:
    p = get_locked(db, Project, project_id, key_share_ok=key_share_ok) if lock else db.get(Project, project_id)
    if p is None:
        raise not_found("Project")
    return p


def set_pay_basis(p: Project, basis: str | None, lo: int | None, hi: int | None) -> None:
    """Hourly or task-based. A task-based project needs the minimum and maximum minutes one task takes (set by ops),
    which turn capacity into a range of expected tasks and earnings. Existing engagement terms keep their own unit."""
    basis = basis or p.pay_basis or "hour"
    if basis == "task":
        lo = lo if lo is not None else p.min_minutes_per_task
        hi = hi if hi is not None else p.max_minutes_per_task
        if not lo or not hi:
            raise DomainError("minutes_per_task_required",
                              "Give the minimum and maximum minutes per task for a task-based project", 422)
        if lo > hi:
            raise DomainError("invalid_minutes_per_task", "The minimum minutes per task can't be above the maximum", 422)
        p.pay_basis, p.min_minutes_per_task, p.max_minutes_per_task = "task", lo, hi
    else:
        p.pay_basis, p.min_minutes_per_task, p.max_minutes_per_task = "hour", None, None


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
    set_pay_basis(p, body.pay_basis, body.min_minutes_per_task, body.max_minutes_per_task)
    for vid in body.assessment_version_ids:
        v = db.get(AssessmentVersion, vid)
        if v is None:
            raise not_found("Assessment version")
        if v.status != "published":
            raise DomainError("version_not_published", f"'{v.definition.name}' v{v.version} is a draft; publish it first", 409)
    from app.modules.interviews.library import replace_links

    replace_links(db, p, "assessments", "assessment_version_id", list(dict.fromkeys(body.assessment_version_ids)),
                  lambda v: ProjectAssessment(assessment_version_id=v))
    if body.interview_version_ids is not None:
        # Before anyone is invited the list can be edited freely; afterwards only the audited interview transition
        # changes it (checked in update_project).
        from app.modules.interviews.library import set_project_interviews

        set_project_interviews(db, p, body.interview_version_ids)


def create_project(db: Session, body: ProjectIn, actor: User) -> Project:
    p = Project(status="open", created_by=actor.id)
    _apply(db, p, body)
    db.add(p)
    db.flush()
    enqueue(db, "project.changed", {"project_id": str(p.id)}, f"project:{p.id}:{clock.now().timestamp()}")
    audit.record(db, actor_id=actor.id, entity_type="project", entity_id=p.id, action="project_created")
    return p


def update_project(db: Session, p: Project, body: ProjectIn, actor: User) -> Project:
    from app.core.db import get_locked

    # Same project-row lock as invite() and the interview transition, held to commit, so an update and a first
    # invitation can't both act on the state from before the other. FOR NO KEY UPDATE (still exclusive among writers)
    # so it can then wait for the commitment lock without deadlocking a staffing acceptance's allocation insert.
    p = get_locked(db, Project, p.id, key_share_ok=True)
    from app.modules.workforce.staffing import lock_project_commitments

    # Dates (and status) decide which recurring hours count toward the project's committed total, which a staffing
    # acceptance checks under this lock: a date change waits for an acceptance in progress, and the next one sees it.
    lock_project_commitments(db, p.id)
    old = [i.interview_version_id for i in p.interviews]
    has_members = db.scalar(select(func.count()).where(ProjectMembership.project_id == p.id))
    if has_members and body.interview_version_ids is not None and list(dict.fromkeys(body.interview_version_ids)) != old:
        raise DomainError("use_interview_transition", "This project has invitations, so its interviews change only through "
                          "the interview library's 'Use on jobs and projects' step, with a reason.", 409)
    old_range = p.task_minutes
    _apply(db, p, body)
    if p.task_minutes != old_range:
        # Task-based demand is planned at the slowest expected pace: open requests follow the new range, so their
        # tasks, minute target and remaining tasks stay on one planning range.
        from app.modules.workforce import staffing

        staffing.retarget_task_requests(db, p, actor)
    enqueue(db, "project.changed", {"project_id": str(p.id)}, f"project:{p.id}:{clock.now().timestamp()}")
    audit.record(db, actor_id=actor.id, entity_type="project", entity_id=p.id, action="project_updated")
    return p


def set_project_status(db: Session, p: Project, status: str, actor: User) -> Project:
    if status not in ("open", "closed"):
        raise DomainError("invalid_status", "Status must be open or closed", 422)
    from app.core.db import get_locked
    from app.modules.workforce.staffing import lock_project_commitments

    # Reopening brings members' recurring hours back into the committed total a staffing acceptance checks: take the
    # same locks as a date change (no-key row lock, then the commitment lock).
    p = get_locked(db, Project, p.id, key_share_ok=True)
    lock_project_commitments(db, p.id)
    previous, p.status = p.status, status
    audit.record(db, actor_id=actor.id, entity_type="project", entity_id=p.id, action="project_status", from_state=previous, to_state=status)
    return p


def project_text(p: Project) -> str:
    return "\n".join([p.name, p.description, " ".join(p.mandatory_skills), " ".join(p.preferred_skills), " ".join(p.domains)])


def embed_project(db: Session, project_id: str) -> None:
    """Worker handler for 'project.changed'. Records which text and which embedding space the vector came from,
    so matching can tell when it no longer describes the project."""
    p = db.get(Project, project_id)
    if p is None:
        return
    embedder = get_embedder()
    text = project_text(p)
    digest = content_hash(text)
    if p.embedding is not None and p.embedding_model == embedder.space_id and p.embedding_content_hash == digest:
        return
    vector = embedder.embed(text)  # the slow call runs without holding the row lock
    # Lock and re-read before writing, so vector, space label and content hash are written together over the
    # committed row: a concurrent writer (e.g. a re-embed in another space) can't leave one space's label on
    # another space's vector.
    p = get_locked(db, Project, p.id)
    if content_hash(project_text(p)) != digest:
        return  # the project changed meanwhile; its own project.changed event embeds the new text
    p.embedding, p.embedding_model, p.embedding_content_hash = vector, embedder.space_id, digest


def _transition(db: Session, m: ProjectMembership, target: str, actor_id, reason: str | None = None) -> None:
    MEMBERSHIP.assert_can(m.status, target)
    previous, m.status = m.status, target
    audit.record(db, actor_id=actor_id, entity_type="membership", entity_id=m.id, expert_id=m.expert_id,
                 action="membership_status", from_state=previous, to_state=target, reason=reason,
                 meta={"project_id": str(m.project_id)})


def invite(db: Session, project: Project, body: InviteIn, actor: User, match_snapshot: dict | None = None) -> ProjectMembership:
    from app.core.db import get_locked

    # Lock and re-read the project before snapshotting its assessment and interview links, so a concurrent update or
    # interview transition either finishes first (and we copy its links) or waits for this invitation (and sees it).
    project = get_locked(db, Project, project.id)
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
                               weekly_hours=body.weekly_hours, rate_unit=body.rate_unit or project.pay_basis, notes=body.notes)]
    db.add(m)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise conflict("already_invited", "This expert is already invited to or working on this project")
    build_requirements(db, expert.id, [a.assessment_version_id for a in project.assessments], membership_id=m.id)
    from app.modules.interviews import library

    library.build_requirements(db, expert.id, [i.interview_version_id for i in project.interviews], membership_id=m.id)
    audit.record(db, actor_id=actor.id, entity_type="membership", entity_id=m.id, expert_id=expert.id, action="invited",
                 to_state="invited", meta={"project_id": str(project.id), "rate": str(body.rate)})
    notify(db, expert.user_id, "project_invite", f"Project invitation: {project.name}",
           "Review the terms and accept to continue.", "/expert/projects")
    return m


def own_membership(db: Session, expert: ExpertProfile, membership_id: uuid.UUID) -> ProjectMembership:
    m = db.get(ProjectMembership, membership_id)
    if m is None or m.expert_id != expert.id:
        raise not_found("Membership")
    return m


def respond(db: Session, expert: ExpertProfile, membership_id: uuid.UUID, accept: bool, actor: User,
            declarations: list[str] | None = None) -> ProjectMembership:
    from app.modules.compliance import policy as cp

    m = get_locked(db, ProjectMembership, membership_id)
    if m is None or m.expert_id != expert.id:
        raise not_found("Invitation")
    if m.status != "invited":
        raise conflict("not_invited", "This invitation has already been answered")
    if not accept:
        _transition(db, m, "declined", actor.id)
    else:
        # Onboarding checkpoint: the project's declarations (confidentiality and the project's own) at the current
        # project policy version.
        required = cp.project_declarations(db, m.project_id)
        cp.enforce(cp.Decision(cp.missing_declarations(required, declarations)))
        cp.record_declarations(db, actor.id, "membership", m.id, required)
        m.current_terms.accepted_at = clock.now()
        reqs = _requirements(db, m)
        _transition(db, m, "ready" if _all_met(db, m, reqs) else "requirements_pending", actor.id)
    m.responded_at = clock.now()
    notify_ops(db, "invite_response", f"{expert.full_name} {'accepted' if accept else 'declined'} {m.project.name}", "", f"/ops/projects/{m.project_id}", project_id=m.project_id)
    return m


def _requirements(db: Session, m: ProjectMembership):
    from app.modules.assessments.models import AssessmentRequirement

    return db.scalars(select(AssessmentRequirement).where(AssessmentRequirement.membership_id == m.id).order_by(AssessmentRequirement.position)).all()


def _all_met(db: Session, m: ProjectMembership, reqs) -> bool:
    from app.modules.interviews import library

    return all(r.status == "satisfied" for r in reqs) and library.all_satisfied(db, membership_id=m.id)


def refresh_membership(db: Session, membership_id: uuid.UUID) -> None:
    db.flush()
    # Lock and re-read the row so a removal or decline that committed meanwhile is seen, not overwritten.
    m = get_locked(db, ProjectMembership, membership_id)
    reqs = _requirements(db, m)
    if m.status == "requirements_pending" and _all_met(db, m, reqs):
        _transition(db, m, "ready", None)
        notify_ops(db, "membership_ready", f"Ready to assign: {m.project.name}", "", f"/ops/projects/{m.project_id}",
                   project_id=m.project_id)
    elif m.status == "ready" and not _all_met(db, m, reqs):
        _transition(db, m, "requirements_pending", None, "Project test result changed")


def assignment_blockers(db: Session, m: ProjectMembership, project: Project) -> list[Blocker]:
    """Everything that must hold at the moment of assignment, re-checked against current data (not the state the
    membership was in when the expert was invited or matched)."""
    blockers: list[Blocker] = []
    if project.status != "open":
        blockers.append(Blocker("project_closed", "Project is not open"))
    if m.status in ("declined", "removed", "completed", "expired", "withdrawn"):
        blockers.append(Blocker("membership_inactive", f"Invitation is {m.status}"))
    elif m.status == "assigned":
        blockers.append(Blocker("already_assigned", "Expert is already assigned"))
    # Terms: the current version must be accepted, whatever the membership status says.
    terms = m.current_terms
    if terms is None or terms.accepted_at is None:
        version = f" (v{terms.version})" if terms else ""
        blockers.append(Blocker("terms_not_accepted", f"Expert has not accepted the current project terms{version}"))
    # Project tests: a step marked satisfied must still rest on a passed attempt that hasn't expired.
    now = clock.now()
    for r in _requirements(db, m):
        name = r.version.definition.name
        if r.status == "satisfied":
            attempt = db.get(AssessmentAttempt, r.satisfying_attempt_id) if r.satisfying_attempt_id else None
            if attempt is None or attempt.status != "passed" or not attempt.valid_until or attempt.valid_until <= now:
                # The linked pass lapsed, but another valid pass on the same version still qualifies.
                attempt = valid_pass(db, m.expert_id, r.version_id) or attempt
            if attempt is None or attempt.status != "passed":
                blockers.append(Blocker("project_test_invalid", f"Project test '{name}' no longer has a passing result"))
            elif attempt.valid_until is None or attempt.valid_until <= now:
                blockers.append(Blocker("project_test_expired", f"Project test '{name}' pass expired; it must be retaken"))
        else:
            blockers.append(Blocker("project_test_pending" if r.status == "pending" else "project_test_failed",
                                    f"Project test '{name}' {'not passed yet' if r.status == 'pending' else 'failed'}"))
    # Interview qualifications snapshotted on this membership (a pass on the required version, still valid).
    from app.modules.interviews import library

    blockers.extend(library.requirement_blockers(db, library.requirements_for(db, membership_id=m.id), m.expert_id, "assignment"))
    # Mandatory requirements, against the expert's current confirmed profile.
    expert = db.get(ExpertProfile, m.expert_id)
    blockers.extend(evaluate(project, expert).blockers)
    blockers.extend(readiness(db, m.expert_id).blockers)
    # Shared compliance policy service: project declarations at the current policy version (blocked) and a confirmed
    # integrity violation on record (human review: an admin can proceed with a reason, like other eligibility checks).
    from app.modules.compliance.policy import membership_findings

    for f in membership_findings(db, m, stage="assignment"):
        blockers.append(Blocker(f.code, f.explanation, overridable=f.severity == "human_review"))
    assigned = db.scalar(select(func.count()).where(ProjectMembership.project_id == project.id, ProjectMembership.status == "assigned")) or 0
    if m.status != "assigned" and assigned >= project.capacity:
        blockers.append(Blocker("capacity_full", f"Project is at capacity ({assigned}/{project.capacity})"))
    return blockers


def can_override_eligibility(user: User) -> bool:
    return user.has_role("admin")


def assign(db: Session, membership_id: uuid.UUID, actor: User, override: OverrideIn | None = None) -> ProjectMembership:
    """Assign a ready expert. Eligibility blockers (missing mandatory skill, too little or unverified experience)
    may be overridden by an admin with a reason and the exact blocker messages they reviewed, so an override never
    covers a blocker that appeared or changed after the decision was made. Nothing else is overridable."""
    m = db.get(ProjectMembership, membership_id)
    if m is None:
        raise not_found("Membership")
    # Lock the project row: concurrent assignments serialise here, so capacity can't be exceeded. FOR NO KEY UPDATE: this
    # transaction later waits for the commitment lock, whose holder (a staffing acceptance) inserts an allocation that
    # takes FOR KEY SHARE on this row; FOR UPDATE would deadlock with it.
    project = get_project(db, m.project_id, lock=True, key_share_ok=True)
    # Share-lock the expert row so the eligibility check reads one committed profile revision (a profile save takes
    # this row first). Taken before the membership lock: start_attempt locks expert, then membership, too.
    db.execute(select(ExpertProfile.id).where(ExpertProfile.id == m.expert_id).with_for_update(read=True))
    m = get_locked(db, ProjectMembership, m.id)
    from app.modules.workforce.staffing import lock_project_commitments

    # Recurring hours add to the project's committed minutes, which a staffing acceptance checks under this lock.
    lock_project_commitments(db, project.id)
    db.expire(db.get(ExpertProfile, m.expert_id))  # re-read the profile (and its skills) under the share lock
    blockers = assignment_blockers(db, m, project)
    hard = [b for b in blockers if not b.overridable]
    soft = [b for b in blockers if b.overridable]
    if hard or (soft and override is None):
        raise conflict("assignment_blocked", "This expert can't be assigned yet", blockers)
    applied = None
    if soft:
        if not can_override_eligibility(actor):
            raise DomainError("override_forbidden", "Only an admin can assign despite eligibility blockers", 403, soft)
        reason = (override.reason or "").strip()
        if len(reason) < 10:
            raise DomainError("reason_required", "Explain why this expert should be assigned despite the blockers (10+ characters)", 422, soft)
        if {b.message for b in soft} != set(override.messages):
            raise conflict("override_mismatch", "The blockers changed; review them and confirm the override again", soft)
        applied = {"codes": sorted({b.code for b in soft}), "messages": [b.message for b in soft], "reason": reason,
                   "by": str(actor.id), "at": clock.now().isoformat()}
        m.eligibility_override = applied
    _transition(db, m, "assigned", actor.id, applied["reason"] if applied else None)
    m.assigned_at = clock.now()
    if applied:
        audit.record(db, actor_id=actor.id, entity_type="membership", entity_id=m.id, expert_id=m.expert_id,
                     action="eligibility_override", reason=applied["reason"],
                     meta={"project_id": str(project.id), "codes": applied["codes"], "messages": applied["messages"]})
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
    from app.modules.workforce.service import release_membership

    release_membership(db, m, reason)
    expert = db.get(ExpertProfile, m.expert_id)
    notify(db, expert.user_id, "membership_ended", f"{m.project.name}: {'removed from project' if target == 'removed' else 'project completed'}",
           "", "/expert/projects")
    return m


def to_membership_out(db: Session, m: ProjectMembership, include_blockers: bool = True) -> MembershipOut:
    expert = db.get(ExpertProfile, m.expert_id)
    steps = []
    for r in _requirements(db, m):
        score = db.scalar(select(AssessmentAttempt.final_score).where(AssessmentAttempt.id == r.satisfying_attempt_id)) if r.satisfying_attempt_id else None
        status = r.status
        if status == "satisfied" and r.satisfying_attempt_id:
            valid_until = db.scalar(select(AssessmentAttempt.valid_until).where(AssessmentAttempt.id == r.satisfying_attempt_id))
            if (valid_until is None or valid_until <= clock.now()) and valid_pass(db, m.expert_id, r.version_id) is None:
                status = "expired"  # the expert can retake it from My projects
        steps.append(StepStatus(requirement_id=r.id, name=r.version.definition.name, status=status, carried_over=r.carried_over, score=score))
    t = m.current_terms
    blockers = assignment_blockers(db, m, m.project) if include_blockers and m.status in ("invited", "requirements_pending", "ready") else []
    return MembershipOut(
        id=m.id, project_id=m.project_id, project_name=m.project.name, client_name=m.project.client.name if m.project.client else None,
        expert_id=m.expert_id, expert_name=expert.full_name, status=m.status, invited_at=m.invited_at, assigned_at=m.assigned_at,
        ended_at=m.ended_at, end_reason=m.end_reason,
        terms=TermsOut.model_validate(t, from_attributes=True) if t else None,
        steps=steps, interview_steps=_interview_steps(db, m), blockers=[BlockerOut(code=b.code, message=b.message, overridable=b.overridable) for b in blockers],
        # Ops-only record (admin id, internal rationale); the expert's own view leaves it out.
        eligibility_override=m.eligibility_override if include_blockers else None,
        credit=_credit(db, m) if include_blockers else None,
    )


def _interview_steps(db: Session, m: ProjectMembership) -> list[dict]:
    from app.modules.interviews import library

    return [library.requirement_out(db, r, m.expert_id) for r in library.requirements_for(db, membership_id=m.id)]


def _credit(db: Session, m: ProjectMembership) -> dict:
    from app.modules.sourcing.service import membership_credit

    return membership_credit(db, m)


def to_project_out(db: Session, p: Project, with_members: bool = False) -> ProjectOut:
    from app.modules.interviews.library import steps_out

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
        weekly_hours=p.weekly_hours, pay_basis=p.pay_basis or "hour",
        min_minutes_per_task=p.min_minutes_per_task, max_minutes_per_task=p.max_minutes_per_task,
        payment_frequency=p.payment_frequency, monthly_cutoff_day=p.monthly_cutoff_day,
        start_date=p.start_date, end_date=p.end_date, assessments=assessments, memberships=members,
        interviews=steps_out(db, p.interviews, None),
    )
