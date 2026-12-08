"""Resolve the project a record really belongs to, from the database (never from the request).

`None` in a result means "a platform record with no project" (evergreen recruitment, a catalogue interview, a pilot
review): only an admin or the holder of the matching platform permission may act on it. Shared qualifications (an
assessment attempt or an interview session) can count for several projects at once, so their resolvers return a set.
"""
from __future__ import annotations

import uuid

from sqlalchemy import exists, func, literal, or_, select
from sqlalchemy.orm import Session

from app.core.errors import conflict, not_found
from app.modules.access.scope import Scope


def _get(db: Session, model, ident, what: str):
    obj = db.get(model, ident)
    if obj is None:
        raise not_found(what)
    return obj


# --- Single-project records -----------------------------------------------------------------------------------

def job(db: Session, scope: Scope, job_id: uuid.UUID, permission: str = "talent.manage", lock: bool = False):
    """lock=True takes the job-row lock first and checks the project read under it, so a concurrent move to a project
    this user doesn't manage can't slip in between the check and the write (edits and status changes)."""
    from app.core.db import get_locked
    from app.modules.jobs.models import Job

    j = get_locked(db, Job, job_id) if lock else db.get(Job, job_id)
    if j is None:
        raise not_found("Job")
    scope.check(j.project_id, permission, "Job")
    return j


def application(db: Session, scope: Scope, app_id: uuid.UUID, lock_job: bool = False):
    """lock_job=True takes the parent job-row lock (the one job edits, moves and apply take) and checks the project read
    under it, for the rest of the transaction: a move waits until the decision commits, and a decision made after a
    move sees the new project. Job before application, the same order as apply and job edits."""
    from app.core.db import get_locked
    from app.modules.applications.models import Application
    from app.modules.jobs.models import Job

    a = _get(db, Application, app_id, "Application")
    if lock_job:
        j = get_locked(db, Job, a.job_id)
        scope.check(j.project_id, "talent.manage", "Application")
        return a
    scope.check(a.job.project_id, "talent.manage", "Application")
    return a


def project(db: Session, scope: Scope, project_id: uuid.UUID, lock: bool = False):
    from app.modules.projects.service import get_project

    scope.check(project_id, None, "Project")
    return get_project(db, project_id, lock=lock)


def membership(db: Session, scope: Scope, membership_id: uuid.UUID):
    from app.modules.projects.models import ProjectMembership

    m = _get(db, ProjectMembership, membership_id, "Membership")
    scope.check(m.project_id, None, "Membership")
    return m


def staffing_request(db: Session, scope: Scope, request_id: uuid.UUID):
    from app.modules.workforce.models import StaffingRequest

    r = _get(db, StaffingRequest, request_id, "Staffing request")
    scope.check(r.project_id, None, "Staffing request")
    return r


def by_project_column(db: Session, scope: Scope, model, ident: uuid.UUID, what: str, permission: str | None = None):
    """Any record with its own `project_id` column (hub resources, proposal forms, proposals, work records ...)."""
    obj = _get(db, model, ident, what)
    scope.check(obj.project_id, permission, what)
    return obj


def offer_project(db: Session, offer, lock_job: bool = False) -> uuid.UUID | None:
    """A platform offer made from a project job's application belongs to that project; otherwise it's platform.
    lock_job=True (offer writes) reads the project under the parent job-row lock, as resolve.application does."""
    if offer.application_id is None:
        return None
    from app.core.db import get_locked
    from app.modules.applications.models import Application
    from app.modules.jobs.models import Job

    a = db.get(Application, offer.application_id)
    if a is None:
        return None
    return get_locked(db, Job, a.job_id).project_id if lock_job else a.job.project_id


def support_project(req) -> uuid.UUID | None:
    return req.project_id


# --- Shared qualifications -------------------------------------------------------------------------------------

def projects_of_attempt(db: Session, attempt) -> set[uuid.UUID | None]:
    """Projects an assessment attempt counts for: requirements it satisfied, or still-unsatisfied requirements for the
    same version on this expert's applications and memberships (a requirement satisfied by another attempt doesn't
    open this one to that project). None: an evergreen application or no requirement at all."""
    from app.modules.applications.models import Application
    from app.modules.assessments.models import AssessmentRequirement
    from app.modules.jobs.models import Job
    from app.modules.projects.models import ProjectMembership

    rows = db.execute(
        select(Job.project_id, ProjectMembership.project_id)
        .select_from(AssessmentRequirement)
        .outerjoin(Application, Application.id == AssessmentRequirement.application_id)
        .outerjoin(Job, Job.id == Application.job_id)
        .outerjoin(ProjectMembership, ProjectMembership.id == AssessmentRequirement.membership_id)
        .where(or_(AssessmentRequirement.satisfying_attempt_id == attempt.id,
                   (AssessmentRequirement.version_id == attempt.version_id)
                   & AssessmentRequirement.satisfying_attempt_id.is_(None)
                   & or_(Application.expert_id == attempt.expert_id, ProjectMembership.expert_id == attempt.expert_id)))
    ).all()
    out: set[uuid.UUID | None] = {job_pid if mem_pid is None else mem_pid for job_pid, mem_pid in rows}
    return out or {None}


def projects_of_session(db: Session, session) -> set[uuid.UUID | None]:
    from app.modules.applications.models import Application
    from app.modules.interviews.models import InterviewRequirement
    from app.modules.jobs.models import Job
    from app.modules.projects.models import ProjectMembership

    out: set[uuid.UUID | None] = set()
    if session.membership_id:
        m = db.get(ProjectMembership, session.membership_id)
        out.add(m.project_id if m else None)
    if session.application_id:
        a = db.get(Application, session.application_id)
        out.add(a.job.project_id if a else None)
    rows = db.execute(
        select(Job.project_id, ProjectMembership.project_id)
        .select_from(InterviewRequirement)
        .outerjoin(Application, Application.id == InterviewRequirement.application_id)
        .outerjoin(Job, Job.id == Application.job_id)
        .outerjoin(ProjectMembership, ProjectMembership.id == InterviewRequirement.membership_id)
        # Requirements this session satisfied, and this expert's pending requirements on the same version (a session
        # started from the catalogue has no application or membership until it is decided).
        .where(or_(InterviewRequirement.satisfying_session_id == session.id,
                   (InterviewRequirement.version_id == session.version_id) & (InterviewRequirement.status == "pending")
                   & InterviewRequirement.satisfying_session_id.is_(None)
                   & or_(Application.expert_id == session.expert_id, ProjectMembership.expert_id == session.expert_id)))).all()
    out |= {job_pid if mem_pid is None else mem_pid for job_pid, mem_pid in rows}
    return out or {None}


def _attempt_requirement_rows(attempt_cls):
    """Correlated requirement rows of an attempt (the same rows projects_of_attempt reads), with their project."""
    from app.modules.applications.models import Application
    from app.modules.assessments.models import AssessmentRequirement
    from app.modules.jobs.models import Job
    from app.modules.projects.models import ProjectMembership

    pid = func.coalesce(ProjectMembership.project_id, Job.project_id)
    rows = (select(literal(1)).select_from(AssessmentRequirement)
            .outerjoin(Application, Application.id == AssessmentRequirement.application_id)
            .outerjoin(Job, Job.id == Application.job_id)
            .outerjoin(ProjectMembership, ProjectMembership.id == AssessmentRequirement.membership_id)
            .where(or_(AssessmentRequirement.satisfying_attempt_id == attempt_cls.id,
                       (AssessmentRequirement.version_id == attempt_cls.version_id)
                       & AssessmentRequirement.satisfying_attempt_id.is_(None)
                       & or_(Application.expert_id == attempt_cls.expert_id,
                             ProjectMembership.expert_id == attempt_cls.expert_id))))
    return rows, pid


def attempt_in_view(scope: Scope, permission: str | None = "talent.manage"):
    """SQL form of queues.in_view_any(scope, projects_of_attempt(...)): filter attempts in the query, before any
    limit, instead of loading every attempt and resolving each one. tests/test_project_scope.py checks that both
    agree."""
    from app.modules.assessments.models import AssessmentAttempt

    rows, pid = _attempt_requirement_rows(AssessmentAttempt)
    clause = exists(rows.where(pid.is_not(None), scope.where(pid)))
    if scope.platform(permission):  # None: no requirement at all, or an evergreen one
        clause = clause | ~exists(rows) | exists(rows.where(pid.is_(None)))
    return clause


def session_in_view(scope: Scope, permission: str | None = "talent.manage"):
    """SQL form of queues.in_view_any(scope, projects_of_session(...))."""
    from app.modules.applications.models import Application
    from app.modules.interviews.models import InterviewRequirement, InterviewSession as S
    from app.modules.jobs.models import Job
    from app.modules.projects.models import ProjectMembership

    pid = func.coalesce(ProjectMembership.project_id, Job.project_id)
    rows = (select(literal(1)).select_from(InterviewRequirement)
            .outerjoin(Application, Application.id == InterviewRequirement.application_id)
            .outerjoin(Job, Job.id == Application.job_id)
            .outerjoin(ProjectMembership, ProjectMembership.id == InterviewRequirement.membership_id)
            .where(or_(InterviewRequirement.satisfying_session_id == S.id,
                       (InterviewRequirement.version_id == S.version_id) & (InterviewRequirement.status == "pending")
                       & InterviewRequirement.satisfying_session_id.is_(None)
                       & or_(Application.expert_id == S.expert_id, ProjectMembership.expert_id == S.expert_id))))
    own_m = select(ProjectMembership.project_id).where(ProjectMembership.id == S.membership_id)
    own_a = select(Job.project_id).select_from(Application).join(Job, Job.id == Application.job_id).where(Application.id == S.application_id)
    clause = (exists(own_m.where(scope.where(ProjectMembership.project_id)))
              | exists(own_a.where(Job.project_id.is_not(None), scope.where(Job.project_id)))
              | exists(rows.where(pid.is_not(None), scope.where(pid))))
    if scope.platform(permission):
        clause = (clause | exists(own_a.where(Job.project_id.is_(None))) | exists(rows.where(pid.is_(None)))
                  | (S.membership_id.is_(None) & S.application_id.is_(None) & ~exists(rows))
                  | (S.membership_id.is_not(None) & ~exists(own_m)))
    return clause


def check_any(scope: Scope, projects: set[uuid.UUID | None], permission: str | None, what: str) -> None:
    """A shared record is reachable when any project it counts for is one the user manages (or it is a platform
    record and the user holds the permission)."""
    for pid in projects:
        if pid is None:
            if scope.is_admin or (permission and permission in scope.permissions):
                return
        elif scope.can_access(pid):
            return
    raise not_found(what)


def _version_requirement_projects(db: Session, req_model, version_id, expert_id) -> set[uuid.UUID | None]:
    """Projects of every requirement on this version for this expert, whatever its status (a decision can re-point a
    satisfied, expired or failed step too, so deciding must cover all of them, not only the ones a reader sees)."""
    from app.modules.applications.models import Application
    from app.modules.jobs.models import Job
    from app.modules.projects.models import ProjectMembership

    if version_id is None:
        return set()
    rows = db.execute(
        select(Job.project_id, ProjectMembership.project_id)
        .select_from(req_model)
        .outerjoin(Application, Application.id == req_model.application_id)
        .outerjoin(Job, Job.id == Application.job_id)
        .outerjoin(ProjectMembership, ProjectMembership.id == req_model.membership_id)
        .where(req_model.version_id == version_id,
               or_(Application.expert_id == expert_id, ProjectMembership.expert_id == expert_id))).all()
    return {job_pid if mem_pid is None else mem_pid for job_pid, mem_pid in rows}


def lock_decision_subject(db: Session, expert_id) -> None:
    """Taken before a decision's all-project check: the expert row, FOR NO KEY UPDATE, the lock every requirement
    creator takes before adding a requirement for this expert. So no requirement on another project can appear between
    the check and the decision's write; one created first is seen by the check (each statement reads what's committed)."""
    from app.modules.experts.models import ExpertProfile

    db.execute(select(ExpertProfile.id).where(ExpertProfile.id == expert_id).with_for_update(key_share=True))


def decision_projects_of_attempt(db: Session, attempt) -> set[uuid.UUID | None]:
    """Projects a review of this attempt can change: everything the attempt counts for, plus every requirement on the
    same version for this expert (review propagates to all of them). Reads keep using projects_of_attempt."""
    from app.modules.assessments.models import AssessmentRequirement

    # A requirement this attempt satisfied is on its version, so the version's requirements cover projects_of_attempt.
    return _version_requirement_projects(db, AssessmentRequirement, attempt.version_id, attempt.expert_id) or {None}


def decision_projects_of_session(db: Session, session) -> set[uuid.UUID | None]:
    """Projects a decision, void or adjustment of this interview can change (see decision_projects_of_attempt)."""
    from app.modules.interviews.models import InterviewRequirement

    out = projects_of_session(db, session)
    extra = _version_requirement_projects(db, InterviewRequirement, session.version_id, session.expert_id)
    if extra and out == {None} and not (session.membership_id or session.application_id):
        out = set()  # {None} was only the "no project" placeholder
    return out | extra or {None}


def check_decide(scope: Scope, projects: set[uuid.UUID | None], permission: str, what: str) -> None:
    """Deciding a shared result changes every project it counts for (requirements, readiness, application review). The
    decider must manage all of them: an admin, a holder of the platform permission, or ops assigned to every linked
    project. Ops who can see the record but not all its projects get a 409 that names the reason, not a partial
    decision."""
    if scope.is_admin or permission in scope.permissions:
        return
    if all(pid is not None and scope.can_access(pid) for pid in projects):
        return
    raise conflict("decision_spans_projects",
                   f"This {what.lower()} also counts for a project you don't manage, so a talent owner or an admin "
                   "decides it")


def attempt(db: Session, scope: Scope, attempt_id: uuid.UUID):
    from app.modules.assessments.models import AssessmentAttempt

    t = _get(db, AssessmentAttempt, attempt_id, "Attempt")
    check_any(scope, projects_of_attempt(db, t), "talent.manage", "Attempt")
    return t


def interview_session(db: Session, scope: Scope, session_id: uuid.UUID):
    from app.modules.interviews.models import InterviewSession

    s = _get(db, InterviewSession, session_id, "Interview")
    check_any(scope, projects_of_session(db, s), "talent.manage", "Interview")
    return s


# --- Experts ---------------------------------------------------------------------------------------------------

def expert_projects(db: Session, expert_id: uuid.UUID) -> set[uuid.UUID]:
    """Every project an expert has a relationship with: a membership (any status), an application or invitation to
    one of its jobs, a proposal, a staffing offer or a staffing-interest response."""
    from app.modules.applications.models import Application
    from app.modules.jobs.models import Job
    from app.modules.projects.models import ProjectMembership
    from app.modules.proposals.models import Proposal
    from app.modules.sourcing.models import JobInvitation
    from app.modules.workforce.models import AllocationReservation, StaffingInterest, StaffingRequest

    ids: set[uuid.UUID] = set(db.scalars(select(ProjectMembership.project_id).where(ProjectMembership.expert_id == expert_id)))
    ids |= set(db.scalars(select(Job.project_id).join(Application, Application.job_id == Job.id)
                          .where(Application.expert_id == expert_id, Job.project_id.is_not(None))))
    ids |= set(db.scalars(select(Job.project_id).join(JobInvitation, JobInvitation.job_id == Job.id)
                          .where(JobInvitation.expert_id == expert_id, Job.project_id.is_not(None))))
    ids |= set(db.scalars(select(Proposal.project_id).where(Proposal.expert_id == expert_id)))
    ids |= set(db.scalars(select(StaffingRequest.project_id).join(AllocationReservation, AllocationReservation.staffing_request_id == StaffingRequest.id)
                          .where(AllocationReservation.expert_id == expert_id)))
    ids |= set(db.scalars(select(StaffingRequest.project_id).join(StaffingInterest, StaffingInterest.staffing_request_id == StaffingRequest.id)
                          .where(StaffingInterest.expert_id == expert_id)))
    return ids


def expert_access(db: Session, scope: Scope, expert_id: uuid.UUID) -> str:
    """full: the general talent pool owner (admin or talent.manage) sees the whole record.
    project: the expert has a relationship with a project the user manages; they see that project's records only.
    summary: anyone else gets the purpose-limited candidate summary used for talent discovery."""
    if scope.has("talent.manage"):
        return "full"
    if expert_projects(db, expert_id) & scope.assigned:
        return "project"
    return "summary"


def subject_projects(db: Session, subject_type: str, subject_id: uuid.UUID) -> set[uuid.UUID | None]:
    """Projects of an integrity-review subject (an assessment attempt or a proposal)."""
    if subject_type == "attempt":
        from app.modules.assessments.models import AssessmentAttempt

        t = db.get(AssessmentAttempt, subject_id)
        return projects_of_attempt(db, t) if t else {None}
    if subject_type == "proposal":
        from app.modules.proposals.models import Proposal

        p = db.get(Proposal, subject_id)
        return {p.project_id} if p else {None}
    return {None}
