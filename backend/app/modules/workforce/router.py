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
from app.core.security import require_expert
from app.modules.access import resolve
from app.modules.access.scope import Scope, ops_scope, require_admin_scope
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile
from app.modules.workforce import calendar, interest, scheduler, service, staffing
from app.modules.workforce.models import StaffingRequest, WeeklyAvailability

router = APIRouter(prefix="/api/v1", tags=["workforce"])


class AvailabilityIn(BaseModel):
    hours: float = Field(ge=0, le=80)


class ReviewIn(BaseModel):
    note: str = Field(min_length=2, max_length=2000)


class StaffingIn(BaseModel):
    week_start: date
    mode: Literal["incremental", "target"] = "incremental"
    hours: float | None = Field(default=None, gt=0, le=2000)
    tasks: int | None = Field(default=None, gt=0, le=100000)  # task-based projects: demand in tasks
    skills: list[str] = Field(default_factory=list, max_length=20)
    urgency: Literal["normal", "urgent"] = "normal"
    role: str | None = Field(default=None, max_length=64)
    notes: str = Field(default="", max_length=2000)
    # Staffing-interest opportunity (optional): what experts outside the project are told, and an indicative rate.
    opportunity_title: str | None = Field(default=None, max_length=160)
    opportunity_summary: str | None = Field(default=None, max_length=1000)
    advertised_rate: float | None = Field(default=None, gt=0, le=10000)
    advertised_currency: str | None = Field(default=None, min_length=3, max_length=3)
    rate_unit: Literal["hour", "task", "fixed"] | None = None
    response_deadline: datetime | None = None


class TargetIn(BaseModel):
    expert_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class TaskRangeIn(BaseModel):
    min: int
    max: int


class ShownTermsIn(BaseModel):
    """The terms the card showed when the expert answered (as my_opportunities returned them)."""
    rate: str | None = Field(default=None, max_length=40)
    currency: str | None = Field(default=None, max_length=8)
    rate_unit: str | None = Field(default=None, max_length=16)
    rate_basis: str | None = Field(default=None, max_length=32)
    task_minutes: TaskRangeIn | None = None


class InterestIn(BaseModel):
    action: Literal["interested", "declined", "withdrawn"]
    hours: float | None = Field(default=None, gt=0, le=80)
    # Optional: the expert also confirms their total availability for the week (goes through the validated service).
    total_hours: float | None = Field(default=None, ge=0, le=80)
    # The terms on screen: required with a first answer, which is refused if the live terms changed meanwhile, so the
    # snapshot saved with it is always what the expert saw.
    shown_terms: ShownTermsIn | None = None
    # The offer the card showed (None: no offer). A withdrawal is refused if another offer is linked now (e.g. a retry
    # of a withdrawal that already went through, after ops made a replacement offer), so it never declines one unseen.
    shown_offer_id: uuid.UUID | None = None
    # The card's version (required to withdraw): a replayed withdrawal after a later answer is refused, not reapplied.
    shown_version: int | None = Field(default=None, ge=0)


class OfferIn(BaseModel):
    expert_id: uuid.UUID
    hours: float = Field(gt=0, le=80)
    expires_in_hours: int | None = Field(default=None, ge=1, le=168)
    review_reason: str | None = Field(default=None, max_length=2000)  # needed when a compliance finding asks for review
    # The violation ids shown to ops with the review request; the reason covers only these.
    reviewed_violation_ids: list[Annotated[str, Field(max_length=64)]] | None = Field(default=None, max_length=200)


class RespondIn(BaseModel):
    accept: bool
    # Project declarations confirmed with an acceptance (keys as listed on the offer).
    declarations: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=200)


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
    res = staffing.respond(db, experts.profile_for_user(db, user), reservation_id, body.accept, user, body.declarations)
    db.commit()
    return {"id": str(res.id), "status": res.status}


@router.get("/me/staffing-opportunities")
def my_opportunities(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    """Additional work opportunities for the expert: one card per request and week (deduplicated), whether or not
    they've confirmed availability yet."""
    return interest.my_opportunities(db, experts.profile_for_user(db, user))


@router.post("/me/staffing-opportunities/{interest_id}/respond")
def respond_opportunity(interest_id: uuid.UUID, body: InterestIn, user: User = Depends(require_expert),
                        db: Session = Depends(get_db)):
    e = experts.profile_for_user(db, user)
    interest.respond(db, e, interest_id, body.action, body.hours, body.total_hours, user,
                     shown_terms=body.shown_terms.model_dump() if body.shown_terms else None,
                     shown_offer_id=body.shown_offer_id, shown_version=body.shown_version)
    db.commit()
    return interest.my_opportunities(db, e)


@router.get("/me/profile-refresh")
def my_refresh(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return service.profile_refresh(experts.profile_for_user(db, user))


@router.post("/me/profile-refresh/confirm")
def confirm_refresh(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = service.confirm_profile_fresh(db, experts.profile_for_user(db, user), user)
    db.commit()
    return service.profile_refresh(e)


# --- Ops --------------------------------------------------------------------------------------------------------

def _scoped_capacity(cap: dict, scope: Scope) -> dict:
    """Capacity for ops: totals across all projects (needed to plan without overbooking), but commitments on projects
    the user doesn't manage are merged into one anonymous row, so other projects' names and hours stay private."""
    own, other = [], 0
    for c in cap["commitments"]:
        if scope.can_access(uuid.UUID(c["project_id"])):
            own.append(c)
        else:
            other += c["total_minutes"]
    if other:
        own.append({"project_id": None, "project_name": "Other commitments", "recurring_minutes": None,
                    "one_off_minutes": None, "total_minutes": other, "other_projects": True})
    return {**cap, "commitments": own}


def _experts_in_view(db: Session, scope: Scope, week: date) -> set[uuid.UUID]:
    """Experts committed to (or holding an allocation on) a project in the current view for the week."""
    from app.modules.workforce.models import WeeklyAllocation

    ids = {m.expert_id for m, _ in service._valid_memberships(db, week) if scope.in_view(m.project_id)}
    ids |= set(db.scalars(select(WeeklyAllocation.expert_id).where(
        WeeklyAllocation.week_start == week, WeeklyAllocation.state == "committed", scope.where(WeeklyAllocation.project_id))))
    return ids


def _expert_reachable(db: Session, scope: Scope, expert_id: uuid.UUID) -> bool:
    """An ops user may review an expert's availability when the expert works (or worked) on one of their projects."""
    from app.modules.projects.models import ProjectMembership

    if scope.is_admin:
        return True
    return bool(db.scalar(select(ProjectMembership.id).where(
        ProjectMembership.expert_id == expert_id, ProjectMembership.project_id.in_(scope.assigned or [uuid.uuid4()]),
        ProjectMembership.status.in_(("assigned", "completed", "ready", "requirements_pending"))).limit(1)))


@router.get("/ops/capacity")
def capacity_overview(week_start: date | None = None, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Experts committed to a project in view this week. An admin's All projects view also lists experts who only
    declared availability. Totals are summed from the rows shown."""
    week = week_start or calendar.next_week()
    ids = _experts_in_view(db, scope, week)
    if scope.project_ids is None:
        ids |= set(db.scalars(select(WeeklyAvailability.expert_id).where(WeeklyAvailability.week_start == week)))
    out = []
    for eid in ids:
        e = db.get(ExpertProfile, eid)
        out.append({"expert_id": str(e.id), "name": e.full_name, **_scoped_capacity(service.capacity(db, eid, week), scope),
                    "profile_refresh": service.profile_refresh(e)})
    out.sort(key=lambda r: (r["review_status"] != "needs_review", -r["shortfall_minutes"], r["name"]))
    totals = {k: sum((r[k] or 0) for r in out) for k in ("total_minutes", "committed_minutes", "reserved_minutes",
                                                         "spare_minutes", "shortfall_minutes")}
    totals["unknown_experts"] = sum(1 for r in out if r["total_minutes"] is None)
    return {"week_start": week.isoformat(), "current_week": calendar.current_week().isoformat(),
            "timezone": get_settings().operational_timezone, "totals": totals, "experts": out}


@router.get("/ops/availability-reviews")
def reviews(scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    rows = db.scalars(select(WeeklyAvailability).where(WeeklyAvailability.review_status == "needs_review")
                      .order_by(WeeklyAvailability.week_start)).all()
    out = []
    for r in rows:
        if scope.project_ids is not None and r.expert_id not in _experts_in_view(db, scope, r.week_start):
            continue
        out.append({"id": str(r.id), "expert_id": str(r.expert_id), "name": db.get(ExpertProfile, r.expert_id).full_name,
                    "week_start": r.week_start.isoformat(), "reason": r.review_reason, "late": r.late,
                    "declared_minutes": r.declared_minutes})
    return out


@router.post("/ops/availability-reviews/{row_id}/resolve")
def resolve_review(row_id: uuid.UUID, body: ReviewIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    row = db.get(WeeklyAvailability, row_id)
    if row is None or not _expert_reachable(db, scope, row.expert_id):
        raise not_found("Availability record")
    r = service.resolve_review(db, row_id, body.note, scope.user)
    db.commit()
    return {"id": str(r.id), "review_status": r.review_status}


@router.get("/ops/projects/{project_id}/staffing-requests")
def list_requests(project_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.project(db, scope, project_id)
    rows = db.scalars(select(StaffingRequest).where(StaffingRequest.project_id == project_id)
                      .order_by(StaffingRequest.week_start.desc(), StaffingRequest.created_at.desc())).all()
    return [staffing.summary(db, r) | interest.counts(db, r) for r in rows]


@router.get("/ops/staffing-requests")
def all_requests(status: Literal["open", "all"] = "open", scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Staffing requests across the projects in view (the Capacity page's demand list)."""
    stmt = select(StaffingRequest).where(scope.where(StaffingRequest.project_id))
    if status == "open":
        stmt = stmt.where(StaffingRequest.status.in_(staffing.OPEN))
    rows = db.scalars(stmt.order_by(StaffingRequest.week_start, StaffingRequest.created_at.desc()).limit(200)).all()
    return [staffing.summary(db, r) | interest.counts(db, r) for r in rows]


@router.post("/ops/projects/{project_id}/staffing-requests", status_code=201)
def create_request(project_id: uuid.UUID, body: StaffingIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    r = staffing.create(db, resolve.project(db, scope, project_id), body.week_start, body.mode, body.hours, body.skills,
                        body.urgency, body.role, body.notes, scope.user, tasks=body.tasks)
    interest.set_opportunity(db, r, body.opportunity_title, body.opportunity_summary, body.advertised_rate,
                             body.advertised_currency, body.rate_unit, body.response_deadline)
    db.commit()
    return staffing.summary(db, r)


@router.get("/ops/staffing-requests/{request_id}")
def request_detail(request_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    r = resolve.staffing_request(db, scope, request_id)
    from app.modules.workforce.models import AllocationReservation

    offers = db.scalars(select(AllocationReservation).where(AllocationReservation.staffing_request_id == r.id)
                        .order_by(AllocationReservation.created_at)).all()
    now = clock.now()
    cands = staffing.candidates(db, r)
    for group in ("team", "pool"):
        for c in cands[group]:
            c["capacity"] = _scoped_capacity(c["capacity"], scope)
    return {**staffing.summary(db, r), **cands, **interest.opportunity_out(r),
            "offers": [{"id": str(o.id), "expert_id": str(o.expert_id), "name": db.get(ExpertProfile, o.expert_id).full_name,
                        "minutes": o.minutes, "expires_at": o.expires_at.isoformat(),
                        "status": "expired" if o.status == "offered" and o.expires_at <= now else o.status} for o in offers]}


@router.post("/ops/staffing-requests/{request_id}/offers", status_code=201)
def make_offer(request_id: uuid.UUID, body: OfferIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.staffing_request(db, scope, request_id)
    res = staffing.offer(db, request_id, body.expert_id, body.hours, scope.user, body.expires_in_hours, body.review_reason,
                         body.reviewed_violation_ids)
    interest.offer_issued(db, res)
    db.commit()
    return {"id": str(res.id), "status": res.status, "expires_at": res.expires_at.isoformat()}


@router.post("/ops/staffing-requests/{request_id}/status")
def request_status(request_id: uuid.UUID, body: StatusIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.staffing_request(db, scope, request_id)
    r = staffing.set_status(db, request_id, body.status, scope.user)
    interest.close_request(db, r)
    db.commit()
    return staffing.summary(db, r)


# --- Staffing interest (ops) ------------------------------------------------------------------------------------

@router.get("/ops/staffing-requests/{request_id}/interest-candidates")
def interest_candidates(request_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Who could help with this request, grouped: current members with possible extra hours, existing experts outside
    the project, qualified talent-pool experts, experts whose availability is unconfirmed, and people who'd need more
    qualification or onboarding first. Purpose-limited summaries only."""
    r = resolve.staffing_request(db, scope, request_id)
    return interest.candidates(db, r)


@router.post("/ops/staffing-requests/{request_id}/interest", status_code=201)
def target_interest(request_id: uuid.UUID, body: TargetIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    r = resolve.staffing_request(db, scope, request_id)
    rows = interest.target(db, r, body.expert_ids, scope.user)
    db.commit()
    return {"targeted": len(rows), "responses": interest.responses(db, r)}


@router.get("/ops/staffing-requests/{request_id}/interest")
def interest_responses(request_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    r = resolve.staffing_request(db, scope, request_id)
    return interest.responses(db, r)


@router.post("/ops/scheduler/run")
def run_scheduler(body: RunIn | None = None, scope: Scope = Depends(require_admin_scope), db: Session = Depends(get_db)):
    """Run due jobs now (platform-wide, so admin only). `at` (simulate another instant) is for local/demo
    environments only: in production it could roll a future week forward early."""
    at = body.at if body else None
    if at is not None:
        if get_settings().environment not in ("local", "test", "demo"):
            raise forbidden("Simulated scheduler time is only available in local and demo environments")
        if at.tzinfo is None:
            raise DomainError("invalid_time", "Give a timezone with the time", 422)
    ran = scheduler.run_due(db, at)
    db.commit()
    return {"ran": ran, "at": (at or clock.now()).isoformat()}
