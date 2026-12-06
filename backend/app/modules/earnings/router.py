import uuid
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import DomainError, forbidden
from app.core.security import require_expert, require_ops
from app.modules.auth.models import User
from app.modules.earnings import service
from app.modules.earnings.models import Payout, PerformanceFeedback, WorkRecord
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile
from app.modules.projects.service import get_project

router = APIRouter(prefix="/api/v1", tags=["earnings"])


class PolicyIn(BaseModel):
    payment_frequency: Literal["weekly", "monthly", "on_acceptance"]
    monthly_cutoff_day: int = Field(25, ge=1, le=28)


class RecordIn(BaseModel):
    membership_id: uuid.UUID
    week_start: date
    minutes: int | None = Field(None, ge=0, le=80 * 60)
    units: int | None = Field(None, ge=0, le=100000)
    note: str = Field("", max_length=2000)


class CorrectIn(BaseModel):
    minutes: int | None = Field(None, ge=0, le=80 * 60)
    units: int | None = Field(None, ge=0, le=100000)
    reason: str = Field(min_length=5, max_length=2000)


class DecideIn(BaseModel):
    approve: bool
    reason: str | None = Field(None, max_length=2000)
    confirm_hours: bool = False  # required to approve hourly records whose hours came from the task platform


class ImportIn(BaseModel):
    week_start: date


class PrepareIn(BaseModel):
    as_of: datetime | None = None


class AdvanceIn(BaseModel):
    status: Literal["approved", "processing", "paid"]
    payment_reference: str | None = Field(None, max_length=120)


class FeedbackIn(BaseModel):
    membership_id: uuid.UUID
    week_start: date | None = None
    rating: int | None = Field(None, ge=1, le=5)
    comments: str = Field("", max_length=4000)
    visible_to_expert: bool = True


@router.put("/ops/projects/{project_id}/payment-policy")
def payment_policy(project_id: uuid.UUID, body: PolicyIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    """Applies to work recorded from now on; existing records keep the policy they were created under."""
    p = get_project(db, project_id, lock=True)
    p.payment_frequency, p.monthly_cutoff_day = body.payment_frequency, body.monthly_cutoff_day
    from app.modules.audit import service as audit

    audit.record(db, actor_id=user.id, entity_type="project", entity_id=p.id, action="payment_policy_changed", meta=body.model_dump())
    db.commit()
    return {"payment_frequency": p.payment_frequency, "monthly_cutoff_day": p.monthly_cutoff_day}


@router.get("/ops/work-records")
def list_records(status: str | None = None, project_id: uuid.UUID | None = None, _: User = Depends(require_ops), db: Session = Depends(get_db)):
    stmt = select(WorkRecord).order_by(WorkRecord.week_start.desc(), WorkRecord.created_at.desc()).limit(300)
    if status:
        stmt = stmt.where(WorkRecord.status == status)
    if project_id:
        stmt = stmt.where(WorkRecord.project_id == project_id)
    out = []
    for r in db.scalars(stmt).all():
        out.append({**service.record_out(db, r), "expert_id": str(r.expert_id), "expert_name": db.get(ExpertProfile, r.expert_id).full_name,
                    "entered_by_me": False})
    return out


@router.post("/ops/work-records", status_code=201)
def create_record(body: RecordIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    r = service.record_manual(db, body.membership_id, body.week_start, body.minutes, body.units, body.note, user)
    db.commit()
    return service.record_out(db, r)


@router.post("/ops/work-records/{record_id}/correct")
def correct(record_id: uuid.UUID, body: CorrectIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    r = service.correct(db, record_id, body.minutes, body.units, body.reason, user)
    db.commit()
    return service.record_out(db, r)


@router.post("/ops/work-records/{record_id}/decide")
def decide(record_id: uuid.UUID, body: DecideIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    r = service.decide(db, record_id, body.approve, body.reason, user, body.confirm_hours)
    db.commit()
    return service.record_out(db, r)


@router.post("/ops/task-platform/import")
def import_week(body: ImportIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    out = service.import_week(db, body.week_start, user)
    db.commit()
    return out


@router.post("/ops/payouts/prepare")
def prepare(body: PrepareIn | None = None, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    as_of = body.as_of if body else None
    if as_of is not None and get_settings().environment not in ("local", "test", "demo"):
        raise forbidden("Simulated preparation time is only available in local and demo environments")
    ps = service.prepare_payouts(db, user, as_of)
    db.commit()
    return [service.payout_out(p) for p in ps]


@router.get("/ops/payouts")
def payouts(status: str | None = None, _: User = Depends(require_ops), db: Session = Depends(get_db)):
    stmt = select(Payout).order_by(Payout.created_at.desc()).limit(300)
    if status:
        stmt = stmt.where(Payout.status == status)
    return [{**service.payout_out(p), "expert_id": str(p.expert_id), "expert_name": db.get(ExpertProfile, p.expert_id).full_name}
            for p in db.scalars(stmt).all()]


@router.post("/ops/payouts/{payout_id}/advance")
def advance(payout_id: uuid.UUID, body: AdvanceIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    p = service.advance_payout(db, payout_id, body.status, body.payment_reference, user)
    db.commit()
    return service.payout_out(p)


@router.post("/ops/performance-feedback", status_code=201)
def add_feedback(body: FeedbackIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    if body.rating is None and not body.comments.strip():
        raise DomainError("empty_feedback", "Give a rating or a comment", 422)
    f = service.add_feedback(db, body.membership_id, body.week_start, body.rating, body.comments, body.visible_to_expert, user)
    db.commit()
    return {"id": str(f.id), "status": f.status}


@router.get("/ops/performance-feedback")
def list_feedback(status: str | None = None, _: User = Depends(require_ops), db: Session = Depends(get_db)):
    stmt = select(PerformanceFeedback).order_by(PerformanceFeedback.created_at.desc()).limit(300)
    if status:
        stmt = stmt.where(PerformanceFeedback.status == status)
    return [{"id": str(f.id), "expert_name": db.get(ExpertProfile, f.expert_id).full_name, "week_start": f.week_start.isoformat() if f.week_start else None,
             "rating": f.rating, "quality_score": f.quality_score, "comments": f.comments, "source": f.source,
             "simulated": bool(f.provenance.get("simulated")), "status": f.status, "visible_to_expert": f.visible_to_expert}
            for f in db.scalars(stmt).all()]


@router.post("/ops/performance-feedback/{feedback_id}/publish")
def publish_feedback(feedback_id: uuid.UUID, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    f = service.publish_feedback(db, feedback_id, user)
    db.commit()
    return {"id": str(f.id), "status": f.status}


@router.get("/me/earnings")
def my_earnings(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return service.expert_view(db, experts.profile_for_user(db, user))
