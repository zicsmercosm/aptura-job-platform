import uuid

from sqlalchemy.orm import Session

from app.modules.audit.models import AuditEvent


def _project_of(db: Session, entity_type: str, entity_id: uuid.UUID) -> uuid.UUID | None:
    """The project an audited record belongs to, so project-scoped ops see their own project's history only.
    Unknown entity types stay platform-level (visible to admins). Mirrors the backfills in migrations 0013 and 0015."""
    from app.modules.applications.models import Application
    from app.modules.compliance.models import PolicyRequest, ProjectPolicy, ProjectPolicyDraft
    from app.modules.earnings.models import PerformanceFeedback, WorkRecord
    from app.modules.hub.models import ProjectResource
    from app.modules.jobs.models import Job
    from app.modules.projects.models import Project, ProjectMembership
    from app.modules.proposals.models import Proposal, ProposalForm
    from app.modules.workforce.models import AllocationReservation, StaffingInterest, StaffingRequest

    direct = {"membership": ProjectMembership, "job": Job, "staffing_request": StaffingRequest, "work_record": WorkRecord,
              "proposal": Proposal, "proposal_form": ProposalForm, "project_resource": ProjectResource,
              "project_policy": ProjectPolicy, "performance_feedback": PerformanceFeedback,
              "project_policy_draft": ProjectPolicyDraft, "policy_request": PolicyRequest}
    if entity_type == "project":
        return entity_id if db.get(Project, entity_id) is not None else None
    if entity_type in direct:
        obj = db.get(direct[entity_type], entity_id)
        return getattr(obj, "project_id", None) if obj is not None else None
    if entity_type == "application":
        a = db.get(Application, entity_id)
        return a.job.project_id if a is not None else None
    if entity_type == "allocation_reservation":
        r = db.get(AllocationReservation, entity_id)
        return r.request.project_id if r is not None else None
    if entity_type == "support_request":
        from app.modules.compliance.models import SupportRequest

        sr = db.get(SupportRequest, entity_id)
        return sr.project_id if sr is not None else None
    if entity_type == "job_invitation":
        from app.modules.sourcing.models import JobInvitation

        ji = db.get(JobInvitation, entity_id)
        job = db.get(Job, ji.job_id) if ji is not None else None
        return job.project_id if job is not None else None
    if entity_type == "staffing_interest":
        i = db.get(StaffingInterest, entity_id)
        return i.request.project_id if i is not None else None
    return None


def record(
    db: Session,
    *,
    actor_id: uuid.UUID | None,
    entity_type: str,
    entity_id: uuid.UUID,
    action: str,
    expert_id: uuid.UUID | None = None,
    from_state: str | None = None,
    to_state: str | None = None,
    reason: str | None = None,
    meta: dict | None = None,
    project_id: uuid.UUID | None = None,
) -> AuditEvent:
    if project_id is None:
        with db.no_autoflush:
            project_id = _project_of(db, entity_type, entity_id)
    ev = AuditEvent(
        actor_id=actor_id,
        expert_id=expert_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        from_state=from_state,
        to_state=to_state,
        reason=reason,
        meta=meta or {},
        project_id=project_id,
    )
    db.add(ev)
    return ev
