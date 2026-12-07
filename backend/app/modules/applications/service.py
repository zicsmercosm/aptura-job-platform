import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import get_locked

from app.core import clock
from app.core.errors import Blocker, DomainError, conflict, not_found
from app.core.state import APPLICATION
from app.modules.applications.models import Application
from app.modules.assessments.service import build_requirements
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile
from app.modules.jobs.models import Job
from app.modules.notifications.service import notify, notify_ops
from app.modules.pools.models import PoolMembership


def _transition(db: Session, app: Application, target: str, actor_id: uuid.UUID | None, reason: str | None = None) -> None:
    APPLICATION.assert_can(app.status, target)
    previous = app.status
    app.status = target
    audit.record(db, actor_id=actor_id, entity_type="application", entity_id=app.id, expert_id=app.expert_id,
                 action="application_status", from_state=previous, to_state=target, reason=reason)


def apply(db: Session, expert: ExpertProfile, job_id: uuid.UUID, cover_note: str, actor: User, ref: str | None = None) -> Application:
    from app.modules.sourcing import access, service as sourcing

    # A share lock on the job: applications don't block each other, but an interview transition (which takes the
    # row lock) can't change the job's required steps between reading them here and creating the requirements.
    db.execute(select(Job.id).where(Job.id == job_id).with_for_update(read=True))
    job = db.get(Job, job_id, populate_existing=True)
    if job is None or not access.can_view_expert(db, job, expert.id):
        raise not_found("Open job")
    if expert.profile_confirmed_at is None:
        raise conflict("profile_incomplete", "Confirm your profile before applying",
                       [Blocker("profile_unconfirmed", "Upload your CV and confirm your profile")])
    if db.scalar(select(Application.id).where(Application.expert_id == expert.id, Application.job_id == job.id)):
        raise conflict("already_applied", "You have already applied to this job")
    app = Application(expert_id=expert.id, job_id=job.id, status="submitted", profile_version=expert.profile_version,
                      cover_note=cover_note[:2000], submitted_at=clock.now())
    db.add(app)
    try:
        db.flush()
    except IntegrityError:  # concurrent double-submit
        db.rollback()
        raise conflict("already_applied", "You have already applied to this job")
    channel = sourcing.attribute_application(db, expert, job, app, ref)
    audit.record(db, actor_id=actor.id, entity_type="application", entity_id=app.id, expert_id=expert.id,
                 action="applied", to_state="submitted", meta={"job_id": str(job.id), "source_channel": channel})
    reqs = build_requirements(db, expert.id, [a.assessment_version_id for a in job.assessments], application_id=app.id)
    from app.modules.interviews import library

    ireqs = library.build_requirements(db, expert.id, [i.interview_version_id for i in job.interviews], application_id=app.id)
    carried = sum(r.carried_over for r in reqs) + sum(r.carried_over for r in ireqs)
    if all(r.status == "satisfied" for r in reqs) and all(r.status == "satisfied" for r in ireqs):
        _transition(db, app, "under_review", None)
        notify_ops(db, "application_review", f"New application ready for review: {job.title}", expert.full_name,
                   f"/ops/jobs/{job.id}", project_id=job.project_id)
    else:
        _transition(db, app, "assessing", None)
        notify_ops(db, "application_new", f"New applicant: {job.title}", expert.full_name, f"/ops/jobs/{job.id}",
                   project_id=job.project_id)
    notify(db, actor.id, "application_submitted", f"Application submitted: {job.title}",
           f"{carried} step(s) carried over from earlier assessments." if carried else "Complete the assessment steps to continue.",
           f"/expert/applications/{app.id}")
    db.flush()
    db.refresh(app, ["requirements"])
    return app


def _all_met(db: Session, app: Application) -> bool:
    from app.modules.interviews import library

    return all(r.status == "satisfied" for r in app.requirements) and library.all_satisfied(db, application_id=app.id)


def refresh_application(db: Session, app_id: uuid.UUID) -> None:
    """Recompute status after a requirement changes (called by the assessment engine)."""
    db.flush()
    # Lock and re-read the row so a withdrawal or decision that committed meanwhile is seen, not overwritten.
    app = get_locked(db, Application, app_id)
    db.refresh(app, ["requirements"])
    if app.status not in ("assessing", "under_review"):
        return
    expert = db.get(ExpertProfile, app.expert_id)
    if any(r.status == "failed" for r in app.requirements):
        _transition(db, app, "rejected", None, "Assessment attempts exhausted")
        app.decision_reason = "Assessment attempts exhausted"
        app.decided_at = clock.now()
        notify(db, expert.user_id, "application_closed", f"Application closed: {app.job.title}",
               "You did not pass the required assessment within the allowed attempts.", f"/expert/applications/{app.id}")
    elif app.status == "under_review" and not _all_met(db, app):
        # A step reopened (its pass expired before review finished, or ops added an interview step through the
        # audited transition): back to assessing until it is completed. Never a rejection.
        _transition(db, app, "assessing", None, "A required step is not complete")
    elif app.status == "assessing" and _all_met(db, app):
        _transition(db, app, "under_review", None)
        notify_ops(db, "application_review", f"Ready for review: {app.job.title}", expert.full_name, f"/ops/jobs/{app.job_id}",
                   project_id=app.job.project_id)
        notify(db, expert.user_id, "application_review", f"All steps complete: {app.job.title}",
               "Our team is reviewing your application.", f"/expert/applications/{app.id}")


def decide(db: Session, app_id: uuid.UUID, decision: str, reason: str | None, actor: User) -> Application:
    app = get_locked(db, Application, app_id)
    if app is None:
        raise not_found("Application")
    expert = db.get(ExpertProfile, app.expert_id)
    if decision == "accept":
        from app.modules.assessments.service import _still_valid, valid_pass

        def expired(r) -> bool:  # linked pass expired and no other valid pass on the same version
            return not _still_valid(db, r) and valid_pass(db, app.expert_id, r.version_id) is None

        blockers = [
            Blocker("assessment_incomplete", f"'{r.version.definition.name}' is not passed yet")
            if r.status != "satisfied" else
            Blocker("assessment_expired", f"The pass for '{r.version.definition.name}' has expired and must be retaken")
            for r in app.requirements if r.status != "satisfied" or expired(r)
        ]
        from app.modules.interviews import library

        blockers += library.requirement_blockers(db, library.requirements_for(db, application_id=app.id), app.expert_id, "acceptance")
        stale = [r for r in app.requirements if r.status == "satisfied" and expired(r)]
        if stale and app.status == "under_review":
            # Apply the expiry now rather than leave it for the expert's next click: each step reopens for a retake,
            # or fails if no attempt is left (closing the application). The repair is kept although accept is refused.
            from app.modules.assessments.service import reopen_expired

            for r in stale:
                reopen_expired(db, r)
            db.commit()
        if blockers or app.status != "under_review":
            raise conflict("not_ready", "This application can't be accepted yet", blockers or [Blocker("status", f"Application is {app.status}")])
        _transition(db, app, "accepted", actor.id, reason)
        if app.job.pool_id and not db.scalar(select(PoolMembership.id).where(PoolMembership.pool_id == app.job.pool_id, PoolMembership.expert_id == expert.id)):
            db.add(PoolMembership(pool_id=app.job.pool_id, expert_id=expert.id, source="application", source_ref=app.id, added_by=actor.id))
        notify(db, expert.user_id, "application_accepted", f"Accepted: {app.job.title}",
               "Congratulations! Watch for your offer and onboarding steps.", "/expert/onboarding")
    elif decision == "reject":
        if not (reason and reason.strip()):
            raise DomainError("reason_required", "Give a reason for declining", 422)
        _transition(db, app, "rejected", actor.id, reason)
        notify(db, expert.user_id, "application_declined", f"Update on {app.job.title}",
               "Thank you for applying. We won't be moving forward this time.", f"/expert/applications/{app.id}")
    elif decision == "reopen":
        if not (reason and reason.strip()):
            raise DomainError("reason_required", "Give a reason for reopening", 422)
        _transition(db, app, "under_review", actor.id, reason)
    else:
        raise DomainError("invalid_decision", "Decision must be accept, reject or reopen", 422)
    app.decided_by, app.decided_at, app.decision_reason = actor.id, clock.now(), reason
    return app


def withdraw(db: Session, expert: ExpertProfile, app_id: uuid.UUID, actor: User) -> Application:
    app = get_locked(db, Application, app_id)
    if app is None or app.expert_id != expert.id:
        raise not_found("Application")
    _transition(db, app, "withdrawn", actor.id, "Withdrawn by expert")
    return app
