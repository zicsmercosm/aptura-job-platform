"""Resolve the project a record really belongs to, from the database (never from the request).

`None` in a result means "a platform record with no project" (evergreen recruitment, a catalogue interview, a pilot
review): only an admin or the holder of the matching platform permission may act on it. Shared qualifications (an
assessment attempt or an interview session) can count for several projects at once, so their resolvers return a set.
"""
from __future__ import annotations

import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import not_found
from app.modules.access.scope import Scope


def _get(db: Session, model, ident, what: str):
    obj = db.get(model, ident)
    if obj is None:
        raise not_found(what)
    return obj


# --- Single-project records -----------------------------------------------------------------------------------

def job(db: Session, scope: Scope, job_id: uuid.UUID, permission: str = "talent.manage"):
    from app.modules.jobs.models import Job

    j = _get(db, Job, job_id, "Job")
    scope.check(j.project_id, permission, "Job")
    return j


def application(db: Session, scope: Scope, app_id: uuid.UUID):
    from app.modules.applications.models import Application

    a = _get(db, Application, app_id, "Application")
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


def offer_project(db: Session, offer) -> uuid.UUID | None:
    """A platform offer made from a project job's application belongs to that project; otherwise it's platform."""
    if offer.application_id is None:
        return None
    from app.modules.applications.models import Application

    a = db.get(Application, offer.application_id)
    return a.job.project_id if a else None


def support_project(req) -> uuid.UUID | None:
    return req.project_id


# --- Shared qualifications -------------------------------------------------------------------------------------

def projects_of_attempt(db: Session, attempt) -> set[uuid.UUID | None]:
    """Projects an assessment attempt counts for: requirements it satisfied, or open requirements for the same version
    on this expert's applications and memberships. None: an evergreen application or no requirement at all."""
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
        .where(InterviewRequirement.satisfying_session_id == session.id)).all()
    out |= {job_pid if mem_pid is None else mem_pid for job_pid, mem_pid in rows}
    return out or {None}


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
