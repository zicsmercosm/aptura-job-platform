import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import DomainError, forbidden, not_found
from app.core.security import require_expert, require_ops
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile
from app.modules.projects.service import get_project
from app.modules.workforce import calendar, scheduler, service, staffing
from app.modules.workforce.models import StaffingRequest, WeeklyAvailability

router = APIRouter(prefix="/api/v1", tags=["workforce"])


class AvailabilityIn(BaseModel):
    hours: float = Field(ge=0, le=80)


class ReviewIn(BaseModel):
    note: str = Field(min_length=2, max_length=2000)


class StaffingIn(BaseModel):
    week_start: date
    mode: Literal["incremental", "target"] = "incremental"
    hours: float = Field(gt=0, le=2000)
    skills: list[str] = Field(default_factory=list, max_length=20)
    urgency: Literal["normal", "urgent"] = "normal"
    role: str | None = Field(default=None, max_length=64)
    notes: str = Field(default="", max_length=2000)


class OfferIn(BaseModel):
    expert_id: uuid.UUID
    hours: float = Field(gt=0, le=80)
    expires_in_hours: int | None = Field(default=None, ge=1, le=168)
    review_reason: str | None = Field(default=None, max_length=2000)  # needed when a compliance finding asks for review
    # The violation ids shown to ops with the review request; the reason covers only these.
    reviewed_violation_ids: list[Annotated[str, Field(max_length=64)]] | None = Field(default=None, max_length=200)


class RespondIn(BaseModel):
    accept: bool


class StatusIn(BaseModel):
    status: Literal["closed", "cancelled"]


class RunIn(BaseModel):
    at: datetime | None = None


# --- Expert -----------------------------------------------------------------------------------------------------

@router.get("/me/availability/next")
def my_next_week(preview_phase: Literal["prompt", "reminder", "urgent"] | None = None,
                 user: User = Depends(require_expert), db: Session = Depends(get_db)):
    """Next operational week's capacity, plus the banner phase derived from server time (not from notifications).
    preview_phase lets a local or demo environment show a banner on any day without changing the clock."""
    e = experts.profile_for_user(db, user)
    week = calendar.next_week()
    cap = service.capacity(db, e.id, week)
    phase = calendar.prompt_phase()
    if preview_phase and get_settings().environment in ("local", "test", "demo"):
        phase = preview_phase
    return {**cap, "phase": "none" if cap["confirmed"] else phase, "deadline": cap["starts_at"],
            "current_week": service.capacity(db, e.id, calendar.current_week())}


@router.get("/me/availability/{week_start}")
def my_week(week_start: date, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return service.capacity(db, experts.profile_for_user(db, user).id, week_start)


@router.put("/me/availability/{week_start}")
def set_my_week(week_start: date, body: AvailabilityIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = experts.profile_for_user(db, user)
    service.confirm(db, e, week_start, body.hours, user)
    db.commit()
    return service.capacity(db, e.id, week_start)


@router.get("/me/staffing-offers")
def my_offers(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return staffing.my_offers(db, experts.profile_for_user(db, user))


@router.post("/me/staffing-offers/{reservation_id}/respond")
def respond(reservation_id: uuid.UUID, body: RespondIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    res = staffing.respond(db, experts.profile_for_user(db, user), reservation_id, body.accept, user)
    db.commit()
    return {"id": str(res.id), "status": res.status}


@router.get("/me/profile-refresh")
def my_refresh(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return service.profile_refresh(experts.profile_for_user(db, user))


@router.post("/me/profile-refresh/confirm")
def confirm_refresh(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = service.confirm_profile_fresh(db, experts.profile_for_user(db, user), user)
    db.commit()
    return service.profile_refresh(e)


# --- Ops --------------------------------------------------------------------------------------------------------

@router.get("/ops/capacity")
def capacity_overview(week_start: date | None = None, _: User = Depends(require_ops), db: Session = Depends(get_db)):
    """Every expert with a commitment or an availability record in the week."""
    week = week_start or calendar.next_week()
    ids = {m.expert_id for m, _ in service._valid_memberships(db, week)}
    ids |= set(db.scalars(select(WeeklyAvailability.expert_id).where(WeeklyAvailability.week_start == week)))
    out = []
    for eid in ids:
        e = db.get(ExpertProfile, eid)
        out.append({"expert_id": str(e.id), "name": e.full_name, **service.capacity(db, eid, week),
                    "profile_refresh": service.profile_refresh(e)})
    out.sort(key=lambda r: (r["review_status"] != "needs_review", -r["shortfall_minutes"], r["name"]))
    totals = {k: sum((r[k] or 0) for r in out) for k in ("total_minutes", "committed_minutes", "reserved_minutes",
                                                         "spare_minutes", "shortfall_minutes")}
    totals["unknown_experts"] = sum(1 for r in out if r["total_minutes"] is None)
    return {"week_start": week.isoformat(), "current_week": calendar.current_week().isoformat(),
            "timezone": get_settings().operational_timezone, "totals": totals, "experts": out}


@router.get("/ops/availability-reviews")
def reviews(_: User = Depends(require_ops), db: Session = Depends(get_db)):
    rows = db.scalars(select(WeeklyAvailability).where(WeeklyAvailability.review_status == "needs_review")
                      .order_by(WeeklyAvailability.week_start)).all()
    return [{"id": str(r.id), "expert_id": str(r.expert_id), "name": db.get(ExpertProfile, r.expert_id).full_name,
             "week_start": r.week_start.isoformat(), "reason": r.review_reason, "late": r.late,
             "declared_minutes": r.declared_minutes} for r in rows]


@router.post("/ops/availability-reviews/{row_id}/resolve")
def resolve_review(row_id: uuid.UUID, body: ReviewIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    r = service.resolve_review(db, row_id, body.note, user)
    db.commit()
    return {"id": str(r.id), "review_status": r.review_status}


@router.get("/ops/projects/{project_id}/staffing-requests")
def list_requests(project_id: uuid.UUID, _: User = Depends(require_ops), db: Session = Depends(get_db)):
    rows = db.scalars(select(StaffingRequest).where(StaffingRequest.project_id == project_id)
                      .order_by(StaffingRequest.week_start.desc(), StaffingRequest.created_at.desc())).all()
    return [staffing.summary(db, r) for r in rows]


@router.post("/ops/projects/{project_id}/staffing-requests", status_code=201)
def create_request(project_id: uuid.UUID, body: StaffingIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    r = staffing.create(db, get_project(db, project_id), body.week_start, body.mode, body.hours, body.skills,
                        body.urgency, body.role, body.notes, user)
    db.commit()
    return staffing.summary(db, r)


def _request(db: Session, request_id: uuid.UUID) -> StaffingRequest:
    r = db.get(StaffingRequest, request_id)
    if r is None:
        raise not_found("Staffing request")
    return r


@router.get("/ops/staffing-requests/{request_id}")
def request_detail(request_id: uuid.UUID, _: User = Depends(require_ops), db: Session = Depends(get_db)):
    r = _request(db, request_id)
    from app.modules.workforce.models import AllocationReservation

    offers = db.scalars(select(AllocationReservation).where(AllocationReservation.staffing_request_id == r.id)
                        .order_by(AllocationReservation.created_at)).all()
    now = clock.now()
    return {**staffing.summary(db, r), **staffing.candidates(db, r),
            "offers": [{"id": str(o.id), "expert_id": str(o.expert_id), "name": db.get(ExpertProfile, o.expert_id).full_name,
                        "minutes": o.minutes, "expires_at": o.expires_at.isoformat(),
                        "status": "expired" if o.status == "offered" and o.expires_at <= now else o.status} for o in offers]}


@router.post("/ops/staffing-requests/{request_id}/offers", status_code=201)
def make_offer(request_id: uuid.UUID, body: OfferIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    res = staffing.offer(db, request_id, body.expert_id, body.hours, user, body.expires_in_hours, body.review_reason,
                         body.reviewed_violation_ids)
    db.commit()
    return {"id": str(res.id), "status": res.status, "expires_at": res.expires_at.isoformat()}


@router.post("/ops/staffing-requests/{request_id}/status")
def request_status(request_id: uuid.UUID, body: StatusIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    r = staffing.set_status(db, request_id, body.status, user)
    db.commit()
    return staffing.summary(db, r)


@router.post("/ops/scheduler/run")
def run_scheduler(body: RunIn | None = None, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    """Run due jobs now. `at` (simulate another instant) is for local/demo environments only: in production it
    could roll a future week forward early."""
    at = body.at if body else None
    if at is not None:
        if get_settings().environment not in ("local", "test", "demo"):
            raise forbidden("Simulated scheduler time is only available in local and demo environments")
        if at.tzinfo is None:
            raise DomainError("invalid_time", "Give a timezone with the time", 422)
    ran = scheduler.run_due(db, at)
    db.commit()
    return {"ran": ran, "at": (at or clock.now()).isoformat()}
