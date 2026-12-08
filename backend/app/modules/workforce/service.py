"""Weekly availability and capacity.

Planning values for an expert and week (architecture section 11):
    committed = valid recurring commitments + accepted one-off allocations
    reserved  = unexpired outstanding offers
    spare     = max(0, confirmed capacity - committed - reserved)   only for a confirmed declaration
    shortfall = max(0, committed - declared or carried capacity)
Carried-forward capacity equals the commitments and supplies no spare hours. Unknown stays unknown (None), never 0.

Locking: every capacity change for an expert/week locks that expert's weekly_availability row (created on demand),
after any staffing request row. Offers, acceptances and confirmations therefore serialise per expert/week."""
import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.errors import Blocker, DomainError, conflict, not_found
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile
from app.modules.notifications.service import notify_ops
from app.modules.projects.models import Project, ProjectMembership
from app.modules.workforce import calendar
from app.modules.workforce.models import AllocationReservation, WeeklyAllocation, WeeklyAvailability

MAX_WEEKLY_MINUTES = 80 * 60
MAX_WEEKS_AHEAD = 8


def _blocker(code: str, message: str) -> Blocker:
    return Blocker(code, message)


def week_or_error(week_start: date, allow_current: bool = True) -> date:
    if not calendar.is_week_start(week_start):
        raise DomainError("invalid_week", "Weeks start on Saturday", 422)
    cur = calendar.current_week()
    if week_start < cur or (week_start == cur and not allow_current):
        raise conflict("week_closed", "That week has already started or ended",
                       [_blocker("week_closed", f"The week of {week_start} is closed for changes")])
    if week_start > cur + timedelta(weeks=MAX_WEEKS_AHEAD):
        raise DomainError("week_too_far", f"You can plan up to {MAX_WEEKS_AHEAD} weeks ahead", 422)
    return week_start


# --- Commitments ----------------------------------------------------------------------------------------------

def _valid_memberships(db: Session, week: date, expert_id: uuid.UUID | None = None, project_id: uuid.UUID | None = None):
    """Assigned memberships whose accepted terms recur into this week (project still running that week, and the
    membership assigned before the week ended)."""
    week_end_date = week + timedelta(days=6)
    week_end = calendar.bounds(week)[1]
    stmt = (select(ProjectMembership).join(Project, Project.id == ProjectMembership.project_id)
            .where(ProjectMembership.status == "assigned", Project.status != "closed",
                   ProjectMembership.assigned_at.is_not(None), ProjectMembership.assigned_at < week_end,
                   (Project.end_date.is_(None)) | (Project.end_date >= week),
                   (Project.start_date.is_(None)) | (Project.start_date <= week_end_date)))
    if expert_id:
        stmt = stmt.where(ProjectMembership.expert_id == expert_id)
    if project_id:
        stmt = stmt.where(ProjectMembership.project_id == project_id)
    out = []
    for m in db.scalars(stmt).all():
        terms = next((t for t in reversed(m.terms) if t.accepted_at is not None), None)
        if terms is not None and terms.weekly_hours:
            out.append((m, terms))
    return out


def ensure_recurring(db: Session, week: date, expert_id: uuid.UUID | None = None) -> int:
    """Create this week's recurring allocation for every valid commitment. Idempotent (membership/week unique)."""
    n = 0
    for m, terms in _valid_memberships(db, week, expert_id):
        res = db.execute(insert(WeeklyAllocation).values(
            id=uuid.uuid4(), membership_id=m.id, expert_id=m.expert_id, project_id=m.project_id, week_start=week,
            minutes=terms.weekly_hours * 60, kind="recurring", source_ref="recurring", state="committed",
            terms_version=terms.version,
        ).on_conflict_do_nothing(constraint="uq_allocation_membership_week_ref").returning(WeeklyAllocation.id))
        n += 1 if res.scalar() is not None else 0
    return n


def commitments(db: Session, expert_id: uuid.UUID, week: date) -> list[dict]:
    """Per-project commitments: the stored recurring allocation where one exists, else the projected recurring
    commitment from accepted terms, plus accepted one-off allocations."""
    rows = db.scalars(select(WeeklyAllocation).where(WeeklyAllocation.expert_id == expert_id,
                                                     WeeklyAllocation.week_start == week)).all()
    stored_recurring = {r.membership_id: r for r in rows if r.kind == "recurring"}
    by_project: dict[uuid.UUID, dict] = {}

    def add(project_id, name, minutes, kind):
        d = by_project.setdefault(project_id, {"project_id": str(project_id), "project_name": name,
                                               "recurring_minutes": 0, "one_off_minutes": 0})
        d[f"{kind}_minutes"] += minutes

    valid = _valid_memberships(db, week, expert_id)
    for m, terms in valid:
        r = stored_recurring.get(m.id)
        minutes = (r.minutes if r.state == "committed" else 0) if r else terms.weekly_hours * 60
        add(m.project_id, m.project.name, minutes, "recurring")
    # A stored, still-committed recurring allocation for the current or an earlier week stays an obligation even after
    # its membership ended or the project closed or moved its dates (earned work is not erased). For future weeks only
    # a valid membership counts, so closing a project or shortening it frees those hours at once, and reopening it
    # brings them back without anything to restore.
    projected = {m.id for m, _ in valid}
    earned = week <= calendar.current_week()
    for mid, r in stored_recurring.items():
        if earned and mid not in projected and r.state == "committed":
            add(r.project_id, db.get(Project, r.project_id).name, r.minutes, "recurring")
    for r in rows:
        if r.kind == "one_off" and r.state == "committed":
            add(r.project_id, db.get(Project, r.project_id).name, r.minutes, "one_off")
    out = list(by_project.values())
    for d in out:
        d["total_minutes"] = d["recurring_minutes"] + d["one_off_minutes"]
    return sorted(out, key=lambda d: d["project_name"])


def committed_minutes(db: Session, expert_id: uuid.UUID, week: date) -> int:
    return sum(c["total_minutes"] for c in commitments(db, expert_id, week))


def reserved_minutes(db: Session, expert_id: uuid.UUID, week: date, exclude: uuid.UUID | None = None) -> int:
    stmt = select(func.coalesce(func.sum(AllocationReservation.minutes), 0)).where(
        AllocationReservation.expert_id == expert_id, AllocationReservation.week_start == week,
        AllocationReservation.status == "offered", AllocationReservation.expires_at > clock.now())
    if exclude:
        stmt = stmt.where(AllocationReservation.id != exclude)
    return int(db.scalar(stmt))


# --- Capacity -------------------------------------------------------------------------------------------------

def capacity(db: Session, expert_id: uuid.UUID, week: date) -> dict:
    row = db.scalar(select(WeeklyAvailability).where(WeeklyAvailability.expert_id == expert_id,
                                                     WeeklyAvailability.week_start == week))
    items = commitments(db, expert_id, week)
    committed = sum(c["total_minutes"] for c in items)
    reserved = reserved_minutes(db, expert_id, week)
    source = row.source if row else "unknown"
    confirmed = source.startswith("confirmed_")
    if confirmed:
        total = row.declared_minutes
        spare = max(0, total - committed - reserved)
    elif source == "carried_forward":
        total, spare = row.declared_minutes, 0
    elif committed > 0:
        # Not confirmed and not yet rolled over: existing commitments are assumed to continue; no spare assumed.
        source, total, spare = "assumed_from_commitments", committed, 0
    else:
        total, spare = None, None
    start, end = calendar.bounds(week)
    return {
        "week_start": week.isoformat(), "starts_at": start.isoformat(), "ends_at": end.isoformat(),
        "timezone": get_settings().operational_timezone, "source": source, "confirmed": confirmed,
        "carried": source in ("carried_forward", "assumed_from_commitments"),
        "total_minutes": total, "committed_minutes": committed, "reserved_minutes": reserved,
        "spare_minutes": spare, "shortfall_minutes": max(0, committed - total) if total is not None else 0,
        "confirmed_at": row.confirmed_at.isoformat() if row and row.confirmed_at else None,
        "late": bool(row and row.late), "review_status": row.review_status if row else "none",
        "review_reason": row.review_reason if row else None, "commitments": items,
    }


def lock_row(db: Session, expert_id: uuid.UUID, week: date) -> WeeklyAvailability:
    """The expert/week serialisation point. Created as 'unknown' if absent, then locked."""
    db.execute(insert(WeeklyAvailability).values(
        id=uuid.uuid4(), expert_id=expert_id, week_start=week, source="unknown", baseline_commitment_minutes=0,
        late=False, review_status="none", history=[],
    ).on_conflict_do_nothing(constraint="uq_availability_expert_week"))
    return db.scalar(select(WeeklyAvailability).where(WeeklyAvailability.expert_id == expert_id,
                                                      WeeklyAvailability.week_start == week)
                     .with_for_update().execution_options(populate_existing=True))


def confirm(db: Session, expert: ExpertProfile, week: date, hours: float, actor: User) -> WeeklyAvailability:
    week_or_error(week)
    minutes = round(hours * 60)
    if minutes < 0 or minutes > MAX_WEEKLY_MINUTES:
        raise DomainError("invalid_hours", "Enter between 0 and 80 hours", 422)
    db.execute(select(ExpertProfile.id).where(ExpertProfile.id == expert.id).with_for_update(read=True))
    row = lock_row(db, expert.id, week)
    committed = committed_minutes(db, expert.id, week)
    source = ("confirmed_same" if minutes == committed else
              "confirmed_increase" if minutes > committed else "confirmed_decrease")
    previous = row.declared_minutes if row.source != "unknown" else None
    if row.confirmed_at is not None or row.source == "carried_forward":
        row.history = [*row.history, {"declared_minutes": row.declared_minutes, "source": row.source,
                                      "at": (row.confirmed_at or row.updated_at or clock.now()).isoformat()}]
    late = week == calendar.current_week()
    row.declared_minutes, row.baseline_commitment_minutes, row.source = minutes, committed, source
    row.confirmed_at, row.late = clock.now(), row.late or late
    reasons = []
    if minutes < committed:
        reasons.append(f"Declared {minutes / 60:g}h but committed to {committed / 60:g}h (shortfall {(committed - minutes) / 60:g}h)")
    if late and previous is not None and minutes < previous:
        reasons.append(f"Reduced from {previous / 60:g}h to {minutes / 60:g}h after the week started")
    if reasons:
        row.review_status, row.review_reason, row.review_note, row.reviewed_by = "needs_review", "; ".join(reasons), None, None
        # Told to the teams of the projects the expert is committed to that week (platform owners otherwise).
        for pid in sorted({m.project_id for m, _ in _valid_memberships(db, week, expert.id)}) or [None]:
            notify_ops(db, "availability_review", f"Availability review: {expert.full_name}",
                       f"Week of {week}: {row.review_reason}", "/ops/capacity", project_id=pid)
    audit.record(db, actor_id=actor.id, entity_type="weekly_availability", entity_id=row.id, expert_id=expert.id,
                 action="availability_confirmed", to_state=source,
                 meta={"week_start": week.isoformat(), "declared_minutes": minutes, "committed_minutes": committed,
                       "late": late, "review": bool(reasons)})
    return row


def resolve_review(db: Session, row_id: uuid.UUID, note: str, actor: User) -> WeeklyAvailability:
    from app.core.db import get_locked

    row = get_locked(db, WeeklyAvailability, row_id)
    if row is None:
        raise not_found("Availability record")
    if row.review_status != "needs_review":
        raise conflict("not_in_review", "This availability change is not waiting for review", [])
    row.review_status, row.review_note, row.reviewed_by = "resolved", note, actor.id
    audit.record(db, actor_id=actor.id, entity_type="weekly_availability", entity_id=row.id, expert_id=row.expert_id,
                 action="availability_review_resolved", reason=note)
    return row


def carry_forward(db: Session, week: date) -> dict:
    """Saturday rollover for `week`: create recurring allocations, then give every expert with commitments and no
    confirmation a carried_forward record equal to those commitments. Experts without commitments stay unknown."""
    created = ensure_recurring(db, week)
    carried = 0
    experts = {m.expert_id for m, _ in _valid_memberships(db, week)}
    for eid in sorted(experts):
        row = lock_row(db, eid, week)
        if row.source != "unknown":
            continue
        committed = committed_minutes(db, eid, week)
        declared = min(committed, MAX_WEEKLY_MINUTES)
        row.source, row.declared_minutes, row.baseline_commitment_minutes = "carried_forward", declared, declared
        if committed > MAX_WEEKLY_MINUTES:  # over-committed across projects: carry the cap and ask ops to look
            row.review_status = "needs_review"
            row.review_reason = f"Recurring commitments total {committed / 60:g}h, above the {MAX_WEEKLY_MINUTES // 60}h weekly limit"
            row.review_note, row.reviewed_by = None, None
        carried += 1
    return {"allocations_created": created, "carried_forward": carried}


def release_membership(db: Session, membership: ProjectMembership, reason: str | None) -> None:
    """Ending a membership ends future recurring allocations and outstanding offers; the current week and earlier
    weeks are kept (earned obligations are not erased)."""
    nxt = calendar.next_week()
    for a in db.scalars(select(WeeklyAllocation).where(WeeklyAllocation.membership_id == membership.id,
                                                       WeeklyAllocation.week_start >= nxt,
                                                       WeeklyAllocation.state == "committed")).all():
        a.state, a.released_reason = "released", reason or "membership ended"
    for r in db.scalars(select(AllocationReservation).where(AllocationReservation.membership_id == membership.id,
                                                            AllocationReservation.status == "offered")).all():
        r.status = "released"
        db.flush()  # the offer row is locked (updated) before its interest is probed: offers first, then interests
        from app.modules.workforce import interest

        # The opportunity card stops showing an offer that can't be answered. Membership end holds the membership row,
        # and a withdrawal holds the interest and then waits for the membership: so never wait for the interest here.
        # If it's held, that withdrawal reconciles the released offer itself (or the expiry sweep's repair does).
        if not interest.locked_by_another(db, r):
            interest.offer_answered(db, r)


# --- Profile refresh ------------------------------------------------------------------------------------------

def profile_refresh(p: ExpertProfile, now: datetime | None = None) -> dict:
    s = get_settings()
    now = now or clock.now()
    if p.profile_confirmed_at is None:
        return {"confirmed_at": None, "due_at": None, "due": False, "stale": False, "days_until_due": None}
    due_at = p.profile_confirmed_at + timedelta(days=s.profile_refresh_days)
    return {"confirmed_at": p.profile_confirmed_at.isoformat(), "due_at": due_at.isoformat(), "due": now >= due_at,
            "stale": now >= due_at + timedelta(days=s.profile_stale_after_days),
            "days_until_due": (due_at - now).days}


def confirm_profile_fresh(db: Session, expert: ExpertProfile, actor: User) -> ExpertProfile:
    if expert.profile_confirmed_at is None:
        raise conflict("profile_not_confirmed", "Finish and confirm your profile first", [])
    expert.profile_confirmed_at = clock.now()
    audit.record(db, actor_id=actor.id, entity_type="expert_profile", entity_id=expert.id, expert_id=expert.id,
                 action="profile_refresh_confirmed")
    return expert
