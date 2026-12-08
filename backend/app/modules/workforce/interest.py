"""Demand-driven staffing interest: after raising a staffing request, ops ask relevant experts whether they'd like
extra work that week, and experts answer from their dashboard.

What this module never does:
* reserve or allocate capacity (interest is not an offer; offers and acceptances stay in staffing.py);
* assume availability (no expert is treated as having 40 hours: unknown capacity stays unknown, and the illustrative
  target is only ever a labelled hint);
* turn indicative capacity into confirmed capacity (only the expert's own confirmation, through
  service.confirm, does that);
* tell an expert outside the project which project it is (they see the opportunity title only).

Capacity for one expert and week (integer minutes, Saturday-to-Friday week):
    confirmed spare  = max(0, declared capacity - commitments - active reservations)      (confirmed declaration)
    indicative spare = max(0, preferred or last-known weekly capacity - commitments - reservations)   (otherwise)

Lock order matches staffing.py: staffing request row, then the expert row, then the expert/week availability row,
then the interest row."""
from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.db import get_locked
from app.core.errors import Blocker, DomainError, conflict, not_found
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile
from app.modules.notifications.models import Notification
from app.modules.notifications.service import notify, notify_ops
from app.modules.projects.models import Project, ProjectMembership
from app.modules.workforce import calendar, service
from app.modules.workforce.models import AllocationReservation, StaffingInterest, StaffingRequest, WeeklyAvailability

STATUSES = ("awaiting_response", "interested", "declined", "withdrawn", "offer_issued", "accepted", "expired")
LIVE = ("awaiting_response", "interested", "offer_issued")
COHORTS = ("member", "existing_expert", "talent_pool", "unconfirmed", "needs_qualification")
COHORT_LABELS = {
    "member": "Current project members who may add hours",
    "existing_expert": "Existing experts outside the project",
    "talent_pool": "Qualified talent-pool experts",
    "unconfirmed": "Suitable experts with unconfirmed availability",
    "needs_qualification": "Need further qualification or onboarding first",
}
NOTICE = ("Expressing interest is not an assignment or a promise of work or payment. The team may offer you hours "
          "based on demand; nothing is committed until you accept an offer.")


# --- Opportunity on the staffing request -------------------------------------------------------------------------

def set_opportunity(db: Session, r: StaffingRequest, title: str | None, summary: str | None, rate: float | None,
                    currency: str | None, unit: str | None, deadline) -> None:
    if rate is not None and not currency:
        raise DomainError("currency_required", "Give the currency of the advertised rate", 422)
    if deadline is not None:
        if deadline.tzinfo is None:
            raise DomainError("invalid_time", "Give a timezone with the response deadline", 422)
        if deadline > calendar.bounds(r.week_start)[0]:
            raise DomainError("deadline_after_week_start", "The response deadline must be before the week starts", 422)
    r.opportunity_title = (title or "").strip()[:160] or None
    r.opportunity_summary = (summary or "").strip()[:1000] or None
    r.advertised_rate = Decimal(str(rate)) if rate is not None else None
    r.advertised_currency = currency.upper() if currency else None
    r.rate_unit = unit or ((r.project.pay_basis or "hour") if rate is not None else None)
    r.response_deadline = deadline


def opportunity_out(r: StaffingRequest) -> dict:
    return {"opportunity_title": r.opportunity_title, "opportunity_summary": r.opportunity_summary,
            "advertised_rate": str(r.advertised_rate) if r.advertised_rate is not None else None,
            "advertised_currency": r.advertised_currency, "rate_unit": r.rate_unit,
            "response_deadline": r.response_deadline.isoformat() if r.response_deadline else None}


def deadline(r: StaffingRequest):
    """Responses close at the request's deadline, or when the week starts, whichever is first."""
    start = calendar.bounds(r.week_start)[0]
    return min(r.response_deadline, start) if r.response_deadline else start


def accepting_responses(r: StaffingRequest) -> bool:
    from app.modules.workforce.staffing import OPEN

    return r.status in OPEN and clock.now() < deadline(r) and r.project.status != "closed"


# --- Capacity and compensation -------------------------------------------------------------------------------------

def last_known_minutes(db: Session, expert_id: uuid.UUID, week) -> int | None:
    """The most recent capacity the expert confirmed themselves (never a carried-forward or unknown row)."""
    return db.scalar(select(WeeklyAvailability.declared_minutes).where(
        WeeklyAvailability.expert_id == expert_id, WeeklyAvailability.week_start < week,
        WeeklyAvailability.source.like("confirmed_%")).order_by(WeeklyAvailability.week_start.desc()).limit(1))


def potential(db: Session, expert: ExpertProfile, week) -> dict:
    """Confirmed or indicative spare capacity, with its basis. Unknown stays None."""
    cap = service.capacity(db, expert.id, week)
    committed, reserved = cap["committed_minutes"], cap["reserved_minutes"]
    out = {"committed_minutes": committed, "reserved_minutes": reserved, "confirmed": cap["confirmed"],
           "declared_minutes": cap["total_minutes"] if cap["confirmed"] else None,
           "confirmed_spare_minutes": None, "indicative_spare_minutes": None, "indicative_basis": None,
           "illustrative_target_minutes": None}
    if cap["confirmed"]:
        out["confirmed_spare_minutes"] = max(0, cap["total_minutes"] - committed - reserved)
        return out
    if expert.weekly_availability_hours:
        base, basis = expert.weekly_availability_hours * 60, "profile_preference"
    else:
        base, basis = last_known_minutes(db, expert.id, week), "last_confirmed_week"
    if base is not None:
        out["indicative_spare_minutes"] = max(0, base - committed - reserved)
        out["indicative_basis"] = basis
    else:
        # Unknown: ask the expert. The illustrative target is a labelled hint for the form, never a capacity.
        out["illustrative_target_minutes"] = get_settings().staffing_illustrative_weekly_hours * 60
    return out


def task_range(minutes: int, tm: tuple[int, int]) -> dict:
    """Expected tasks in this time: at the slowest (max minutes) and fastest (min minutes) pace ops set, rounded down."""
    return {"min": minutes // tm[1], "max": minutes // tm[0]}


def spare_tasks(project, pot: dict) -> dict | None:
    """Expected tasks that fit in the spare time (confirmed, else indicative) on a task-based project; None if unknown."""
    tm = project.task_minutes
    spare = pot["confirmed_spare_minutes"] if pot["confirmed"] else pot["indicative_spare_minutes"]
    return task_range(spare, tm) if tm and spare is not None else None


def _tm_cols(comp: dict) -> dict:
    tm = comp.get("task_minutes") if comp["rate_unit"] == "task" else None
    return {"min_minutes_per_task": tm[0] if tm else None, "max_minutes_per_task": tm[1] if tm else None}


def _terms(comp: dict) -> dict:
    return {"rate": comp["rate"], "currency": comp["currency"], "rate_unit": comp["rate_unit"],
            "rate_basis": comp["basis"], **_tm_cols(comp)}


def _snapshot_tm(i: StaffingInterest) -> tuple[int, int] | None:
    return (i.min_minutes_per_task, i.max_minutes_per_task) if i.min_minutes_per_task and i.max_minutes_per_task else None


def compensation(db: Session, r: StaffingRequest, expert_id: uuid.UUID) -> dict:
    """The rate that would apply: the member's accepted engagement terms, else the request's advertised rate (or the
    project's default rate), labelled indicative."""
    m = db.scalar(select(ProjectMembership).where(ProjectMembership.project_id == r.project_id,
                                                  ProjectMembership.expert_id == expert_id,
                                                  ProjectMembership.status == "assigned"))
    terms = next((t for t in reversed(m.terms) if t.accepted_at is not None), None) if m else None
    p = r.project
    # The minutes-per-task range ops set, for an estimate on per-task rates (labelled as an estimate).
    mpt = p.task_minutes
    if terms is not None:
        return {"rate": terms.rate, "currency": terms.currency, "rate_unit": terms.rate_unit, "basis": "engagement_terms",
                "indicative": False, "task_minutes": mpt}
    if r.advertised_rate is not None:
        return {"rate": r.advertised_rate, "currency": r.advertised_currency, "rate_unit": r.rate_unit or p.pay_basis or "hour",
                "basis": "advertised", "indicative": True, "task_minutes": mpt}
    if p.default_rate is not None:
        return {"rate": p.default_rate, "currency": p.currency, "rate_unit": p.pay_basis or "hour", "basis": "project_default",
                "indicative": True, "task_minutes": mpt}
    return {"rate": None, "currency": None, "rate_unit": None, "basis": "none", "indicative": True, "task_minutes": None}


def earnings(comp: dict, minutes: int | None) -> dict:
    """Potential additional gross earnings. Hourly: interested hours x hourly rate. Per task: the hours become expected
    tasks with the project's expected minutes per task (rounded down), x the per-task rate, labelled an estimate
    because pay is per accepted task. Without that expected time, or for fixed pay, the rate is shown with no estimate.
    Never a total across currencies."""
    if comp["rate"] is None:
        return {"amount": None, "currency": None, "method": "no_rate", "note": "Compensation will be confirmed in any offer"}
    tm = comp.get("task_minutes")
    if comp["rate_unit"] == "task" and tm:
        tm_out = {"min": tm[0], "max": tm[1]}
        if not minutes:
            return {"amount": None, "amount_max": None, "currency": comp["currency"], "method": "per_task_estimate",
                    "expected_tasks": None, "task_minutes": tm_out, "note": "Enter hours to see an estimate"}
        tasks = task_range(minutes, tm)
        rate = Decimal(str(comp["rate"]))
        low, high = (Decimal(tasks["min"]) * rate).quantize(Decimal("0.01")), (Decimal(tasks["max"]) * rate).quantize(Decimal("0.01"))
        return {"amount": str(low), "amount_max": str(high), "currency": comp["currency"], "method": "per_task_estimate",
                "expected_tasks": tasks, "task_minutes": tm_out,
                "note": f"Estimate: about {tasks['min']}-{tasks['max']} tasks, at {tm[0]}-{tm[1]} minutes per task as "
                        "set for this work. Paid per accepted task, so actual earnings depend on the tasks you complete "
                        "and that are accepted. Gross, not guaranteed." + (" Indicative rate." if comp["indicative"] else "")}
    if comp["rate_unit"] != "hour":
        return {"amount": None, "currency": comp["currency"], "method": f"per_{comp['rate_unit']}",
                "note": f"Paid {comp['rate']} {comp['currency']} per {comp['rate_unit']}; no hourly estimate"}
    if not minutes:
        return {"amount": None, "currency": comp["currency"], "method": "hourly", "note": "Enter hours to see an estimate"}
    amount = (Decimal(minutes) / 60 * Decimal(str(comp["rate"]))).quantize(Decimal("0.01"))
    return {"amount": str(amount), "currency": comp["currency"], "method": "hourly",
            "note": "Potential gross earnings, before any deductions. Not guaranteed." +
                    (" Indicative rate." if comp["indicative"] else "")}


# --- Ops: who to ask ---------------------------------------------------------------------------------------------

def _requirements(db: Session, r: StaffingRequest, e: ExpertProfile, member: bool) -> list[dict]:
    """Qualification and onboarding still needed before this expert could be offered hours on the project."""
    from app.modules.intelligence.eligibility import evaluate
    from app.modules.onboarding.service import readiness

    out = []
    if not member:
        out += [{"code": b.code, "message": b.message} for b in evaluate(r.project, e).blockers]
        out += [{"code": b.code, "message": b.message} for b in readiness(db, e.id).blockers]
        out.append({"code": "project_invitation", "message": "Join the project through its invitation first"})
    return out


def _skills(e: ExpertProfile) -> set[str]:
    from app.modules.intelligence.eligibility import skill_index

    return set(skill_index(e))


def _candidate(db: Session, r: StaffingRequest, e: ExpertProfile, cohort: str, member_id=None) -> dict:
    pot = potential(db, e, r.week_start)
    reqs = _requirements(db, r, e, member_id is not None)
    existing = db.scalar(select(StaffingInterest).where(StaffingInterest.staffing_request_id == r.id,
                                                        StaffingInterest.expert_id == e.id,
                                                        StaffingInterest.week_start == r.week_start))
    return {"expert_id": str(e.id), "name": e.full_name, "headline": e.headline, "cohort": cohort,
            "membership_id": str(member_id) if member_id else None,
            "matched_skills": sorted(set(r.skills) & _skills(e)), "capacity": pot,
            "spare_tasks": spare_tasks(r.project, pot),
            "requirements": reqs, "interest_status": existing.status if existing else None}


def classify(db: Session, r: StaffingRequest, e: ExpertProfile) -> str | None:
    """Why an expert is relevant to this request (None: not relevant or already fully engaged here)."""
    from app.modules.intelligence.eligibility import evaluate
    from app.modules.onboarding.service import readiness
    from app.modules.sourcing.access import is_internal

    m = db.scalar(select(ProjectMembership.status).where(ProjectMembership.project_id == r.project_id,
                                                         ProjectMembership.expert_id == e.id,
                                                         ProjectMembership.status.in_(("invited", "requirements_pending",
                                                                                       "ready", "assigned"))))
    if m == "assigned":
        return "member"
    if m is not None or e.profile_confirmed_at is None:
        return None  # already in this project's invitation flow, or no confirmed profile yet
    if r.skills and not (set(r.skills) & _skills(e)):
        return None
    elig = evaluate(r.project, e)
    if elig.status == "ineligible" or not readiness(db, e.id).ready:
        return "needs_qualification"
    if not service.capacity(db, e.id, r.week_start)["confirmed"]:
        return "unconfirmed"
    return "existing_expert" if is_internal(db, e.id) else "talent_pool"


def candidates(db: Session, r: StaffingRequest, per_group: int = 25) -> dict:
    groups: dict[str, list[dict]] = {c: [] for c in COHORTS}
    members = db.scalars(select(ProjectMembership).where(ProjectMembership.project_id == r.project_id,
                                                         ProjectMembership.status == "assigned")).all()
    member_ids = {m.expert_id for m in members}
    for m in members:
        groups["member"].append(_candidate(db, r, db.get(ExpertProfile, m.expert_id), "member", m.id))
    others = db.scalars(select(ExpertProfile).where(ExpertProfile.profile_confirmed_at.is_not(None),
                                                    ExpertProfile.id.not_in(member_ids or [uuid.uuid4()]))
                        .order_by(ExpertProfile.full_name)).all()
    for e in others:
        cohort = classify(db, r, e)
        if cohort and cohort != "member":
            groups[cohort].append(_candidate(db, r, e, cohort))

    def spare(c):
        cap = c["capacity"]
        return cap["confirmed_spare_minutes"] if cap["confirmed"] else (cap["indicative_spare_minutes"] or 0)

    # Not yet asked first, so once ops ask the first page the next candidates move up instead of staying out of
    # reach behind rows that are already asked. "more" says how many each group leaves out.
    more = {}
    for k in groups:
        groups[k].sort(key=lambda c: (c["interest_status"] is not None, -len(c["matched_skills"]), -(spare(c) or 0), c["name"]))
        more[k] = max(0, len(groups[k]) - per_group)
        groups[k] = groups[k][:per_group]
    return {"week_start": r.week_start.isoformat(), "labels": COHORT_LABELS, "groups": groups, "more": more,
            "pay_basis": r.project.pay_basis or "hour",
            "task_minutes": {"min": r.project.task_minutes[0], "max": r.project.task_minutes[1]} if r.project.task_minutes else None,
            "accepting_responses": accepting_responses(r), "notice": NOTICE}


def target(db: Session, r: StaffingRequest, expert_ids: list[uuid.UUID], actor: User) -> list[StaffingInterest]:
    """Ask experts for interest. Idempotent per expert, request and week: asking again never creates a second card or
    notification. Only experts relevant to the request (see classify) can be asked."""
    r = get_locked(db, StaffingRequest, r.id)
    service.week_or_error(r.week_start)
    if not accepting_responses(r):
        raise conflict("request_closed", "This staffing request is no longer taking responses")
    out = []
    for eid in dict.fromkeys(expert_ids):
        e = db.get(ExpertProfile, eid)
        cohort = classify(db, r, e) if e is not None else None
        if cohort is None:
            raise DomainError("not_relevant", "One or more experts can't be asked about this request (not found, "
                              "already in the project's invitation flow, or no confirmed profile / matching skills)", 422)
        row = db.scalar(select(StaffingInterest).where(StaffingInterest.staffing_request_id == r.id,
                                                       StaffingInterest.expert_id == e.id,
                                                       StaffingInterest.week_start == r.week_start))
        if row is not None:
            out.append(row)
            continue
        comp = compensation(db, r, e.id)
        m_id = db.scalar(select(ProjectMembership.id).where(ProjectMembership.project_id == r.project_id,
                                                            ProjectMembership.expert_id == e.id,
                                                            ProjectMembership.status == "assigned"))
        row = StaffingInterest(staffing_request_id=r.id, expert_id=e.id, week_start=r.week_start, cohort=cohort,
                               membership_id=m_id, status="awaiting_response", targeted_by=actor.id,
                               notified_at=clock.now(), status_changed_at=clock.now(), rate=comp["rate"],
                               currency=comp["currency"], rate_unit=comp["rate_unit"], rate_basis=comp["basis"],
                               **_tm_cols(comp),
                               history=[])
        db.add(row)
        db.flush()
        _notify_expert(db, e, r)
        audit.record(db, actor_id=actor.id, entity_type="staffing_interest", entity_id=row.id, expert_id=e.id,
                     action="staffing_interest_requested", project_id=r.project_id,
                     meta={"request_id": str(r.id), "cohort": cohort, "week_start": r.week_start.isoformat()})
        out.append(row)
    return out


def _notify_expert(db: Session, e: ExpertProfile, r: StaffingRequest) -> None:
    """One unread 'additional work' notification per expert and week: a second project asking for the same week
    updates it instead of adding another."""
    week = r.week_start.isoformat()
    n = db.scalar(select(Notification).where(Notification.user_id == e.user_id, Notification.kind == "staffing_opportunity",
                                             Notification.read_at.is_(None), Notification.body.contains(week))
                  .order_by(Notification.created_at.desc()).limit(1))
    count = db.scalar(select(func.count()).where(StaffingInterest.expert_id == e.id,
                                                 StaffingInterest.week_start == r.week_start,
                                                 StaffingInterest.status.in_(LIVE))) or 1
    body = f"{count} opportunit{'y' if count == 1 else 'ies'} for the week of {week}. {NOTICE}"
    if n is not None:
        n.title, n.body = "Additional work opportunities", body
    else:
        notify(db, e.user_id, "staffing_opportunity", "Additional work opportunity", body, "/expert")


def responses(db: Session, r: StaffingRequest) -> list[dict]:
    rows = db.scalars(select(StaffingInterest).where(StaffingInterest.staffing_request_id == r.id)
                      .order_by(StaffingInterest.created_at)).all()
    out = []
    for i in rows:
        st = shown_status(i)
        e = db.get(ExpertProfile, i.expert_id)
        comp = {"rate": i.rate, "currency": i.currency, "rate_unit": i.rate_unit, "basis": i.rate_basis,
                "indicative": i.rate_basis != "engagement_terms", "task_minutes": _snapshot_tm(i)}
        out.append({"id": str(i.id), "expert_id": str(i.expert_id), "name": e.full_name, "cohort": i.cohort,
                    "status": st, "interested_minutes": i.interested_minutes,
                    "confirmed_total_minutes": i.confirmed_total_minutes,
                    "capacity": potential(db, e, i.week_start),
                    "rate": str(i.rate) if i.rate is not None else None, "currency": i.currency,
                    "rate_unit": i.rate_unit, "rate_basis": i.rate_basis,
                    "potential_earnings": earnings(comp, i.interested_minutes),
                    "membership_id": str(i.membership_id) if i.membership_id else None,
                    "next_step": _next_step(db, i, r) if st == i.status else None,
                    "responded_at": i.responded_at.isoformat() if i.responded_at else None,
                    "reservation_id": str(i.reservation_id) if i.reservation_id else None})
    return out


def _next_step(db: Session, i: StaffingInterest, r: StaffingRequest) -> str | None:
    if i.status != "interested":
        return None
    member = db.scalar(select(ProjectMembership.id).where(ProjectMembership.project_id == r.project_id,
                                                          ProjectMembership.expert_id == i.expert_id,
                                                          ProjectMembership.status == "assigned"))
    if member is None:
        return "invite_to_project"  # the existing invitation and assignment flow comes first
    if not service.capacity(db, i.expert_id, i.week_start)["confirmed"]:
        return "await_availability_confirmation"
    return "make_offer"


def counts(db: Session, r: StaffingRequest) -> dict:
    rows = db.execute(select(StaffingInterest.status, func.count(), func.coalesce(func.sum(StaffingInterest.interested_minutes), 0))
                      .where(StaffingInterest.staffing_request_id == r.id).group_by(StaffingInterest.status)).all()
    by = {s: (n, m) for s, n, m in rows}
    return {"interest": {"asked": sum(n for n, _ in by.values()),
                         "interested": by.get("interested", (0, 0))[0],
                         "interested_minutes": int(by.get("interested", (0, 0))[1]),
                         "declined": by.get("declined", (0, 0))[0],
                         "awaiting": by.get("awaiting_response", (0, 0))[0]},
            **opportunity_out(r)}


# --- Expert ------------------------------------------------------------------------------------------------------

def shown_status(i: StaffingInterest) -> str:
    """The status a read shows. Reads never write the expiry: a concurrent offer may have moved the row on, and a read
    that saw it earlier must not report "expired" for an interest that has an offer. Writes (respond, closing a
    request) record the expiry under the row lock."""
    if i.status in ("awaiting_response", "interested") and not accepting_responses(i.request):
        return "expired"
    return i.status


def _set(i: StaffingInterest, status: str, actor_id, **extra) -> None:
    i.history = [*(i.history or []), {"status": i.status, "interested_minutes": i.interested_minutes,
                                      "at": (i.status_changed_at or i.created_at or clock.now()).isoformat()}]
    i.status, i.status_changed_at = status, clock.now()
    for k, v in extra.items():
        setattr(i, k, v)


def my_opportunities(db: Session, expert: ExpertProfile) -> dict:
    """One card per request and week, grouped by week, with the expert's capacity for that week shown once."""
    current = calendar.current_week()
    rows = db.scalars(select(StaffingInterest).where(StaffingInterest.expert_id == expert.id,
                                                     StaffingInterest.week_start >= current)
                      .order_by(StaffingInterest.week_start, StaffingInterest.created_at)).all()
    weeks: dict = {}
    for i in rows:
        st = shown_status(i)
        r = i.request
        # Current membership only: the membership saved when the expert was targeted is history, and a removed or
        # completed member no longer sees the client project's name or the request's notes.
        member = db.scalar(select(ProjectMembership.id).where(
            ProjectMembership.project_id == r.project_id, ProjectMembership.expert_id == expert.id,
            ProjectMembership.status.in_(("assigned", "ready", "requirements_pending")))) is not None
        w = weeks.setdefault(i.week_start, {"week_start": i.week_start.isoformat(),
                                            "starts_at": calendar.bounds(i.week_start)[0].isoformat(),
                                            "capacity": potential(db, expert, i.week_start), "opportunities": []})
        # Live terms only before answering; once the expert answered, the snapshot they saw (as responses() shows ops).
        comp = compensation(db, r, expert.id) if i.responded_at is None else \
            {"rate": i.rate, "currency": i.currency, "rate_unit": i.rate_unit, "basis": i.rate_basis,
             "indicative": i.rate_basis != "engagement_terms", "task_minutes": _snapshot_tm(i)}
        from app.modules.workforce.staffing import summary

        w["opportunities"].append({
            "id": str(i.id),
            # Members see their project; anyone else sees only the opportunity's own title.
            "title": r.project.name if member else (r.opportunity_title or "Additional work opportunity"),
            "summary": r.opportunity_summary if not member else (r.opportunity_summary or r.notes or None),
            "is_member": member, "role": r.role, "skills": r.skills, "urgency": r.urgency,
            "remaining_demand_minutes": summary(db, r)["remaining_minutes"],
            "status": st, "interested_minutes": i.interested_minutes,
            "rate": str(comp["rate"]) if comp["rate"] is not None else None, "currency": comp["currency"],
            "rate_unit": comp["rate_unit"], "rate_indicative": comp["indicative"], "rate_basis": comp["basis"],
            "task_minutes": {"min": comp["task_minutes"][0], "max": comp["task_minutes"][1]} if comp.get("task_minutes") else None,
            "potential_earnings": earnings(comp, i.interested_minutes),
            "requirements": _requirements(db, r, expert, member),
            "deadline": deadline(r).isoformat(), "accepting_responses": accepting_responses(r),
            "can_update": st in ("awaiting_response", "interested", "declined", "withdrawn") and accepting_responses(r),
            "can_withdraw": st in ("interested", "offer_issued") and accepting_responses(r),
            "offer_id": str(i.reservation_id) if st == "offer_issued" and i.reservation_id else None,
            # Changes with every answer or offer: a withdrawal names it, so a replayed one can't undo later consent.
            "version": len(i.history or []),
        })
    out = list(weeks.values())
    # Totals per currency only: different currencies are never added together.
    for w in out:
        # Per-task estimates are ranges, so a currency's total is "low" or "low-high".
        by_cur: dict[str, list[Decimal]] = {}
        for o in w["opportunities"]:
            pe = o["potential_earnings"]
            if pe["amount"] and o["status"] in ("interested", "offer_issued", "accepted"):
                t = by_cur.setdefault(pe["currency"], [Decimal(0), Decimal(0)])
                t[0] += Decimal(pe["amount"])
                t[1] += Decimal(pe.get("amount_max") or pe["amount"])
        w["potential_earnings_by_currency"] = {k: str(lo) if lo == hi else f"{lo}-{hi}" for k, (lo, hi) in sorted(by_cur.items())}
    db.flush()
    return {"weeks": out, "notice": NOTICE,
            "illustrative_weekly_hours": get_settings().staffing_illustrative_weekly_hours}


def _shown(comp: dict) -> dict:
    """Terms as the opportunity card shows them (the same strings my_opportunities returns)."""
    tm = comp.get("task_minutes")
    return {"rate": str(comp["rate"]) if comp["rate"] is not None else None, "currency": comp["currency"],
            "rate_unit": comp["rate_unit"], "rate_basis": comp["basis"],
            "task_minutes": {"min": tm[0], "max": tm[1]} if tm else None}


def respond(db: Session, expert: ExpertProfile, interest_id: uuid.UUID, action: str, hours: float | None,
            total_hours: float | None, actor: User, shown_terms: dict | None = None,
            shown_offer_id: uuid.UUID | None = None, shown_version: int | None = None) -> StaffingInterest:
    peek = db.get(StaffingInterest, interest_id)
    if peek is None or peek.expert_id != expert.id:
        raise not_found("Opportunity")
    r = get_locked(db, StaffingRequest, peek.staffing_request_id)
    get_locked(db, ExpertProfile, expert.id)
    service.lock_row(db, expert.id, peek.week_start)
    i = get_locked(db, StaffingInterest, interest_id)
    if not accepting_responses(r):
        if i.status in ("awaiting_response", "interested"):
            _set(i, "expired", actor.id)
            db.commit()
        raise conflict("request_closed", "This opportunity is no longer taking responses")
    if i.status in ("accepted", "expired"):
        raise conflict("interest_closed", f"This opportunity is already {i.status.replace('_', ' ')}")
    # Compensation is fixed by the expert's first answer (interested, declined or withdrawn), at the rate (and task
    # range) shown to them then; responded_at marks that an answer exists. Later answers keep the saved terms, so ops
    # never see a rate the expert didn't, and an expert who declined and comes back later keeps what they were shown.
    terms = {}
    if i.responded_at is None:
        live = compensation(db, r, expert.id)
        # The card the expert answered from may predate a rate change: refuse rather than save terms they didn't see.
        if shown_terms is None:
            raise DomainError("shown_terms_required", "Send the terms shown with your first answer", 422)
        if shown_terms != _shown(live):
            raise conflict("terms_changed", "The pay for this opportunity changed since the page loaded. Check the new "
                           "terms and answer again", [Blocker("terms_changed", "Pay or task range updated")])
        terms = _terms(live)
    # Offers an older API made without linking this interest: an accepted one closes the card, an open one must be
    # answered (a withdrawal declines it below; a decline or new interest can't skip it).
    unlinked = _unlinked_offers(db, i)
    for o in unlinked:  # past its deadline but not yet swept: it's expired, as the sweep would, and blocks nothing
        if o.status == "offered" and o.expires_at <= clock.now():
            o.status = "expired"
    unlinked = [o for o in unlinked if o.status in ("offered", "accepted")]
    taken = next((o for o in unlinked if o.status == "accepted"), None)
    if taken is not None:
        if i.status == "offer_issued" and _linked_live(db, i):
            # A live successor offer is linked: keep that link, so its answer still updates the card. The earlier
            # acceptance stands either way; the new offer is answered from the offers list.
            raise conflict("interest_closed", "You already accepted hours for this opportunity. Answer the new offer "
                           "from your offers list")
        _set(i, "accepted", None, reservation_id=taken.id)
        db.commit()  # keep the reconciliation; only this answer is refused
        raise conflict("interest_closed", "You already accepted an offer for this opportunity, so it can't be "
                       "changed here. Contact the project team to change it")
    if action != "withdrawn" and any(o.status == "offered" for o in unlinked):
        raise conflict("offer_outstanding", "An offer is waiting for you: answer the offer itself, or withdraw")
    if action == "withdrawn":
        if i.status not in ("interested", "offer_issued"):
            raise conflict("nothing_to_withdraw", "There's no interest to withdraw")
        shown = str(shown_offer_id) if shown_offer_id else None
        linked = str(i.reservation_id) if i.status == "offer_issued" and i.reservation_id else None
        if linked != shown or shown_version != len(i.history or []):
            raise conflict("offer_changed", "The offer for this opportunity changed since the page loaded. Check it "
                           "and withdraw again", [Blocker("offer_changed", "A different offer is linked now")])
        if i.status == "offer_issued" and i.reservation_id:
            # Lock order as in the offer flow: membership, then reservation.
            peek_res = db.get(AllocationReservation, i.reservation_id)
            if peek_res is not None:
                get_locked(db, ProjectMembership, peek_res.membership_id)
            res = get_locked(db, AllocationReservation, i.reservation_id)
            if res is not None and res.status != "offered":
                # Closed by a writer that didn't update the interest (e.g. an older worker during a rolling deploy):
                # reconcile first, so an opt-out is never acknowledged over an offer the expert already accepted.
                offer_answered(db, res)
                if i.status == "accepted":
                    db.commit()  # keep the reconciliation; only the withdrawal is refused
                    raise conflict("interest_closed", "You already accepted the offer for this opportunity, so it "
                                   "can't be withdrawn here. Contact the project team to change it")
            elif res is not None:
                # Past its deadline but not yet swept, it's expired as the sweep would (declining it would fail with
                # offer_expired and roll the withdrawal back); otherwise declined. Then the withdrawal is recorded.
                _close_for_withdrawal(db, expert, res, actor)
        for o in unlinked:  # still open: an opt-out declines every offer for this opportunity, linked or not
            _close_for_withdrawal(db, expert, o, actor)
        _set(i, "withdrawn", actor.id, responded_at=clock.now(), **terms)
    elif action == "declined":
        if i.status == "offer_issued":
            raise conflict("offer_outstanding", "An offer is waiting for you: decline the offer itself, or withdraw")
        _set(i, "declined", actor.id, responded_at=clock.now(), interested_minutes=None, **terms)
    else:
        if i.status == "offer_issued":
            raise conflict("offer_outstanding", "An offer has already been made for this opportunity; respond to it instead")
        if hours is None:
            raise DomainError("hours_required", "Say how many extra hours you could provide", 422)
        minutes = round(hours * 60)
        if minutes <= 0:  # e.g. 0.001h: would be stored as "interested" in nothing, and ops could never offer it
            raise DomainError("hours_required", "Say how many extra hours you could provide (at least one minute)", 422)
        confirmed_total = None
        if total_hours is not None:
            # The expert confirms their total weekly availability: the existing validated service records it (review
            # rules, history and late-change handling included). Recurring commitments are untouched.
            service.confirm(db, expert, i.week_start, total_hours, actor)
            confirmed_total = round(total_hours * 60)
        pot = potential(db, expert, i.week_start)
        if pot["confirmed"]:
            if minutes > (pot["confirmed_spare_minutes"] or 0):
                raise conflict("exceeds_spare", "That's more than your confirmed spare time this week",
                               [Blocker("exceeds_spare", f"{(pot['confirmed_spare_minutes'] or 0) / 60:g}h spare after "
                                                         "your commitments and pending offers")])
        else:
            room = service.MAX_WEEKLY_MINUTES - pot["committed_minutes"] - pot["reserved_minutes"]
            if minutes > room:
                raise conflict("exceeds_weekly_limit", "That would take you over the weekly limit",
                               [Blocker("exceeds_weekly_limit", f"At most {max(0, room) / 60:g}h more this week")])
        _set(i, "interested", actor.id, interested_minutes=minutes, responded_at=clock.now(),
             confirmed_total_minutes=confirmed_total if confirmed_total is not None else i.confirmed_total_minutes,
             **terms)
    audit.record(db, actor_id=actor.id, entity_type="staffing_interest", entity_id=i.id, expert_id=expert.id,
                 action=f"staffing_interest_{i.status}", project_id=r.project_id,
                 meta={"request_id": str(r.id), "minutes": i.interested_minutes, "week_start": i.week_start.isoformat()})
    if i.status in ("interested", "withdrawn"):
        notify_ops(db, f"staffing_interest_{i.status}", f"{expert.full_name}: {i.status} "
                   f"({(i.interested_minutes or 0) / 60:g}h)" if i.status == "interested" else f"{expert.full_name} withdrew interest",
                   r.project.name, f"/ops/capacity?request={r.id}", project_id=r.project_id)
    return i


def _unlinked_offers(db: Session, i: StaffingInterest) -> list[AllocationReservation]:
    """Open or accepted offers for this opportunity that the interest doesn't link to (an older API during a rolling
    deploy or rollback made them without updating the interest), locked membership first, then offer, as the offer
    flow does."""
    rows = db.scalars(select(AllocationReservation).where(
        AllocationReservation.staffing_request_id == i.staffing_request_id, AllocationReservation.expert_id == i.expert_id,
        AllocationReservation.week_start == i.week_start, AllocationReservation.status.in_(("offered", "accepted")),
        AllocationReservation.id != i.reservation_id if i.reservation_id else true())
        .order_by(AllocationReservation.id)).all()
    out = []
    for r in rows:
        get_locked(db, ProjectMembership, r.membership_id)
        cur = get_locked(db, AllocationReservation, r.id)
        if cur is not None and cur.status in ("offered", "accepted"):
            out.append(cur)
    return out


def _close_for_withdrawal(db: Session, expert: ExpertProfile, res: AllocationReservation, actor: User) -> None:
    from app.modules.workforce import staffing

    if res.status != "offered":
        return
    if res.expires_at <= clock.now():
        res.status = "expired"  # as the sweep would; declining would fail with offer_expired
        offer_answered(db, res)
    else:
        staffing.respond(db, expert, res.id, False, actor, settle_expired=True)


# --- Hooks from the offer flow ----------------------------------------------------------------------------------

def _for_reservation(db: Session, res: AllocationReservation) -> StaffingInterest | None:
    # Locked and re-read: a concurrent repair (or answer) commits first, so the hooks never write over a status they
    # didn't see. Flushed first (sessions don't autoflush), so the re-read keeps this transaction's own pending changes
    # (e.g. a request just marked filled, which is loaded with the interest).
    db.flush()
    return db.scalar(select(StaffingInterest).where(StaffingInterest.staffing_request_id == res.staffing_request_id,
                                                    StaffingInterest.expert_id == res.expert_id,
                                                    StaffingInterest.week_start == res.week_start)
                     .with_for_update(of=StaffingInterest).execution_options(populate_existing=True))


def _linked_live(db: Session, i: StaffingInterest) -> bool:
    """Whether the offer linked to this interest can still be answered (status 'offered' and not past its deadline,
    even if the expiry sweep hasn't marked it yet)."""
    cur = db.get(AllocationReservation, i.reservation_id) if i.reservation_id else None
    return cur is not None and cur.status == "offered" and cur.expires_at > clock.now()


def locked_by_another(db: Session, res: AllocationReservation) -> bool:
    """For the expiry sweep, which locks offers before interests (the reverse of a withdrawal): whether the offer's
    interest is locked by another transaction right now. The sweep then skips that offer until its next run instead of
    waiting, so it can never deadlock with an expert's withdrawal."""
    iid = db.scalar(select(StaffingInterest.id).where(StaffingInterest.staffing_request_id == res.staffing_request_id,
                                                      StaffingInterest.expert_id == res.expert_id,
                                                      StaffingInterest.week_start == res.week_start))
    if iid is None:
        return False
    return db.scalar(select(StaffingInterest.id).where(StaffingInterest.id == iid)
                     .with_for_update(skip_locked=True)) is None


def offer_issued(db: Session, res: AllocationReservation) -> None:
    i = _for_reservation(db, res)
    if i is None:
        return
    # A replacement offer after the expert declined (or withdrew) is linked too, and so is one issued after the linked
    # offer's deadline but before the sweep marked it expired: the newest live offer is the one its answer updates.
    # An interest closed only by the response deadline is linked too (offers stay possible on an open request), so the
    # opportunity card and the offers list never disagree.
    if i.status in ("awaiting_response", "interested", "declined", "withdrawn", "expired") or (
            i.status == "offer_issued" and i.reservation_id != res.id and not _linked_live(db, i)):
        _set(i, "offer_issued", res.offered_by, reservation_id=res.id)


def _before_offer(i: StaffingInterest) -> str:
    for h in reversed(i.history or []):
        if h.get("status") in ("awaiting_response", "interested", "declined", "withdrawn", "expired"):
            return h["status"]
    return "interested"


def repair_lapsed_links(db: Session) -> int:
    """Interests still showing an offer whose reservation was closed by a writer that didn't update them (e.g. an older
    worker during a rolling deploy): give them the same transition offer_answered would have. Also cards an older API
    never linked to an offer it issued and accepted: they show that acceptance. Runs with every expiry sweep."""
    db.flush()  # the sweep's own transitions first, so they aren't picked up again here
    rows = db.scalars(select(StaffingInterest).join(AllocationReservation, AllocationReservation.id == StaffingInterest.reservation_id)
                      .where(StaffingInterest.status == "offer_issued", AllocationReservation.status != "offered")
                      .with_for_update(skip_locked=True, of=StaffingInterest)).all()
    for i in rows:
        res = db.get(AllocationReservation, i.reservation_id) if i.reservation_id else None
        if res is not None:
            offer_answered(db, res)
    # An offer an older API both issued and accepted (during a rollback) never linked the card, so it can still show
    # the expert as interested (and count for ops) after the hours are committed: the acceptance stands, so show it.
    # A card showing a live offer the upgraded API issued since is left alone; offer_answered settles it when it closes.
    db.flush()
    taken = (select(AllocationReservation.id).where(AllocationReservation.staffing_request_id == StaffingInterest.staffing_request_id,
                                                    AllocationReservation.expert_id == StaffingInterest.expert_id,
                                                    AllocationReservation.week_start == StaffingInterest.week_start,
                                                    AllocationReservation.status == "accepted")
             .order_by(AllocationReservation.responded_at, AllocationReservation.id).limit(1).scalar_subquery())
    unlinked = db.execute(select(StaffingInterest, taken).where(StaffingInterest.status.not_in(("accepted", "offer_issued")),
                                                                taken.is_not(None))
                          .with_for_update(skip_locked=True, of=StaffingInterest)).all()
    for i, res_id in unlinked:
        _set(i, "accepted", None, reservation_id=res_id)
    return len(rows) + len(unlinked)


def _accepted_offer(db: Session, i: StaffingInterest, exclude: uuid.UUID | None = None) -> uuid.UUID | None:
    """An accepted offer for this opportunity (e.g. one an older API accepted without linking the interest)."""
    q = select(AllocationReservation.id).where(
        AllocationReservation.staffing_request_id == i.staffing_request_id, AllocationReservation.expert_id == i.expert_id,
        AllocationReservation.week_start == i.week_start, AllocationReservation.status == "accepted")
    if exclude is not None:
        q = q.where(AllocationReservation.id != exclude)
    return db.scalar(q.limit(1))


def offer_answered(db: Session, res: AllocationReservation) -> None:
    """Called after an expert accepts or declines an offer (and when an offer is released or expires)."""
    i = _for_reservation(db, res)
    if i is None or i.reservation_id != res.id:
        return
    if res.status == "accepted":
        _set(i, "accepted", None)
    elif res.status == "declined" and i.status == "offer_issued":
        _set(i, "declined", None)
    elif res.status in ("released", "expired") and i.status == "offer_issued":
        # An offer that lapses or is released isn't an answer: the card goes back to what the expert last said
        # (still interested, declined, withdrawn, or not answered yet), so it never counts as new interest. An earlier
        # acceptance an older API never linked still stands, though: then the card shows that.
        earlier = _accepted_offer(db, i, exclude=res.id)
        if earlier is not None:
            _set(i, "accepted", None, reservation_id=earlier)
        else:
            _set(i, _before_offer(i), None, reservation_id=None)


def close_request(db: Session, r: StaffingRequest) -> None:
    db.flush()  # the offers this close released are written (locked) first: offers before interests, as everywhere
    for i in db.scalars(select(StaffingInterest).where(StaffingInterest.staffing_request_id == r.id,
                                                       StaffingInterest.status.in_(LIVE))).all():
        # Closing releases open offers; an acceptance (one an older API never linked included) still stands.
        taken = _accepted_offer(db, i)
        if taken is not None:
            _set(i, "accepted", None, reservation_id=taken)
        else:
            _set(i, "expired", None)


__all__ = ["Project"]
