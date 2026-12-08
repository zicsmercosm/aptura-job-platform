"""Ops home: what needs attention now, plus pipeline counts, for the projects in the current view.

Every count is filtered by the caller's project scope on the server. Platform-level queues (identity reviews, CV
processing, duplicate-account flags, background jobs) appear only in a view that includes platform records for a
user allowed to see them; otherwise they are None, so the UI shows "not in this view" rather than a misleading 0."""
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.modules.access import queues
from app.modules.access.resolve import offer_project
from app.modules.access.scope import Scope, ops_scope
from app.modules.applications.models import Application
from app.modules.compliance.models import SupportRequest
from app.modules.experts.models import ExpertDocument, ExpertProfile, IntegritySignal
from app.modules.integrity.models import SubmissionSignal
from app.modules.jobs.models import Job
from app.modules.onboarding.models import IdentityVerification, Offer
from app.modules.outbox.models import OutboxEvent
from app.modules.projects.models import Project, ProjectMembership

router = APIRouter(prefix="/api/v1/ops", tags=["dashboard"])


@router.get("/dashboard")
def dashboard(scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    def count(stmt):
        return db.scalar(stmt) or 0

    platform = scope.platform("talent.manage")
    job_scope = scope.where_or_platform(Job.project_id, "talent.manage")
    by_status = dict(db.execute(select(Application.status, func.count()).join(Job, Job.id == Application.job_id)
                                .where(job_scope).group_by(Application.status)).all())
    assigned = count(select(func.count(func.distinct(ProjectMembership.expert_id)))
                     .where(ProjectMembership.status == "assigned", scope.where(ProjectMembership.project_id)))
    open_projects = db.scalars(select(Project).where(Project.status == "open", scope.where(Project.id))).unique().all()
    gaps = []
    for p in open_projects:
        n = count(select(func.count()).where(ProjectMembership.project_id == p.id, ProjectMembership.status == "assigned"))
        if n < p.capacity:
            gaps.append({"id": str(p.id), "name": p.name, "assigned": n, "capacity": p.capacity})
    sent = db.scalars(select(Offer).where(Offer.status == "sent")).all()
    from app.modules.workforce.models import WeeklyAvailability
    from app.modules.workforce.router import _experts_in_view

    reviews = db.scalars(select(WeeklyAvailability).where(WeeklyAvailability.review_status == "needs_review")).all()
    if scope.project_ids is not None:
        in_view: dict = {}  # per request: one lookup per week, not per review; assignment changes apply next request
        for w in {r.week_start for r in reviews}:
            in_view[w] = _experts_in_view(db, scope, w)
        reviews = [r for r in reviews if r.expert_id in in_view[r.week_start]]
    open_signals = db.scalars(select(SubmissionSignal).where(SubmissionSignal.status == "open")).all()
    return {
        "scope": {"selection": scope.selection, "project_id": str(scope.selected) if scope.selected else None,
                  "includes_platform": platform,
                  # No project and no platform permission: the shell shows the "no projects assigned yet" state.
                  "empty": not scope.is_admin and not scope.assigned and not scope.has_platform_access},
        "talent_pool": count(select(func.count()).select_from(ExpertProfile).where(ExpertProfile.profile_confirmed_at.is_not(None))),
        "open_jobs": count(select(func.count()).where(Job.status == "published", job_scope)),
        "active_projects": len(open_projects),
        "staffed_experts": assigned,
        "pipeline": {
            "assessing": by_status.get("assessing", 0) + by_status.get("submitted", 0),
            "under_review": by_status.get("under_review", 0),
            "accepted": by_status.get("accepted", 0),
            "rejected": by_status.get("rejected", 0),
        },
        "attention": {
            "applications_to_review": by_status.get("under_review", 0),
            "assessments_to_review": len(queues.attempts_to_review(db, scope)),
            "identity_to_review": count(select(func.count()).where(IdentityVerification.status == "pending")) if platform else None,
            "offers_awaiting_expert": sum(1 for o in sent if scope.in_view(offer_project(db, o), "talent.manage")),
            "cv_processing_failed": count(select(func.count()).where(ExpertDocument.kind == "cv", ExpertDocument.processing_status == "failed")) if platform else None,
            "integrity_flags": count(select(func.count(func.distinct(IntegritySignal.expert_id))).where(IntegritySignal.status == "open")) if platform else None,
            "failed_background_jobs": count(select(func.count()).where(OutboxEvent.status == "failed")) if scope.is_admin and scope.selection != "project" else None,
        },
        # Exact totals for the other queues, so the overview needn't download their records (the lists are capped).
        "queues": {
            "availability_reviews": len(reviews),
            "support_open": count(select(func.count()).where(SupportRequest.status == "open",
                                                             scope.where_or_platform(SupportRequest.project_id, "talent.manage"))),
            "integrity_open": len(queues.integrity_signals(db, scope, open_signals)),
        },
        "staffing_gaps": gaps,
    }
