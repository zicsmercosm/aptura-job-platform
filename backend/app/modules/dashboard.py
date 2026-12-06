"""Ops home: what needs attention now, plus pipeline counts."""
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import require_ops
from app.modules.applications.models import Application
from app.modules.assessments.models import AssessmentAttempt
from app.modules.compliance.models import SupportRequest
from app.modules.auth.models import User
from app.modules.experts.models import ExpertDocument, ExpertProfile, IntegritySignal
from app.modules.integrity.models import SubmissionSignal
from app.modules.jobs.models import Job
from app.modules.onboarding.models import IdentityVerification, Offer
from app.modules.outbox.models import OutboxEvent
from app.modules.projects.models import Project, ProjectMembership
from app.modules.workforce.models import WeeklyAvailability

router = APIRouter(prefix="/api/v1/ops", tags=["dashboard"])


@router.get("/dashboard")
def dashboard(_: User = Depends(require_ops), db: Session = Depends(get_db)):
    def count(stmt):
        return db.scalar(stmt) or 0

    by_status = dict(db.execute(select(Application.status, func.count()).group_by(Application.status)).all())
    assigned = count(select(func.count(func.distinct(ProjectMembership.expert_id))).where(ProjectMembership.status == "assigned"))
    open_projects = db.scalars(select(Project).where(Project.status == "open")).unique().all()
    gaps = []
    for p in open_projects:
        n = count(select(func.count()).where(ProjectMembership.project_id == p.id, ProjectMembership.status == "assigned"))
        if n < p.capacity:
            gaps.append({"id": str(p.id), "name": p.name, "assigned": n, "capacity": p.capacity})
    return {
        "talent_pool": count(select(func.count()).select_from(ExpertProfile).where(ExpertProfile.profile_confirmed_at.is_not(None))),
        "open_jobs": count(select(func.count()).where(Job.status == "published")),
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
            "assessments_to_review": count(select(func.count()).where(AssessmentAttempt.status.in_(["auto_graded", "awaiting_review"]))),
            "identity_to_review": count(select(func.count()).where(IdentityVerification.status == "pending")),
            "offers_awaiting_expert": count(select(func.count()).where(Offer.status == "sent")),
            "cv_processing_failed": count(select(func.count()).where(ExpertDocument.kind == "cv", ExpertDocument.processing_status == "failed")),
            "integrity_flags": count(select(func.count(func.distinct(IntegritySignal.expert_id))).where(IntegritySignal.status == "open")),
            "failed_background_jobs": count(select(func.count()).where(OutboxEvent.status == "failed")),
        },
        # Exact totals for the other queues, so the overview needn't download their records (the lists are capped).
        "queues": {
            "availability_reviews": count(select(func.count()).where(WeeklyAvailability.review_status == "needs_review")),
            "support_open": count(select(func.count()).where(SupportRequest.status == "open")),
            "integrity_open": count(select(func.count()).where(SubmissionSignal.status == "open")),
        },
        "staffing_gaps": gaps,
    }
