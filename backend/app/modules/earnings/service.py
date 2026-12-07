"""Work records, payment periods, payouts and performance feedback.

Integrity rules:
- One work record per membership and week, whatever its source, so manual and imported data never double count.
- The rate, currency, unit, terms version and payment policy are copied onto the record when it is created; later
  changes to terms never rewrite history.
- Approval and payout approval need a different person from the one who created or prepared the item.
- A payout holds one currency. Totals are always per currency and never added across currencies.
- An approved record joins at most one payout (unique payout item). A record approved after its period was paid
  joins the next prepared payout and keeps its own work week."""
import uuid
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import get_locked
from app.core.errors import DomainError, conflict, not_found
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.earnings.models import Payout, PayoutItem, PerformanceFeedback, WorkRecord
from app.modules.earnings.provider import get_provider
from app.modules.experts.models import ExpertProfile
from app.modules.notifications.service import notify
from app.modules.projects.models import Project, ProjectMembership
from app.modules.workforce import calendar

CENT = Decimal("0.01")
PAYOUT_FLOW = {"pending": "approved", "approved": "processing", "processing": "paid"}


def _q(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def terms_for_week(m: ProjectMembership, week: date):
    """The accepted terms in force at the end of that week; None if none had been accepted by then (no fallback to
    later terms, so a record always carries the rate that actually applied)."""
    _, end = calendar.bounds(week)
    in_force = [t for t in m.terms if t.accepted_at is not None and t.accepted_at < end]
    return in_force[-1] if in_force else None


def amount_for(minutes: int | None, units: int | None, rate: Decimal, unit: str) -> Decimal:
    if unit == "task":
        if units is None:
            raise DomainError("units_required", "This engagement is paid per task: give the number of tasks", 422)
        return _q(Decimal(units) * rate)
    if unit == "hour":
        if minutes is None:
            raise DomainError("minutes_required", "Give the hours worked", 422)
        return _q(Decimal(minutes) / Decimal(60) * rate)
    if unit == "fixed":
        return _q(rate)  # one fixed amount per approved weekly record; minutes/units are kept for information only
    raise DomainError("unsupported_unit", f"Work records can't be computed for '{unit}' rates (only hourly, per-task or "
                      "fixed); this engagement needs its pay handled outside the platform", 422)


def _create(db: Session, m: ProjectMembership, week: date, minutes, units, source, external_ref, provenance, note, actor) -> WorkRecord:
    if not calendar.is_week_start(week):
        raise DomainError("invalid_week", "Weeks start on Saturday", 422)
    if week > calendar.current_week():
        raise DomainError("future_week", "Work can't be recorded for a future week", 422)
    if m.status not in ("assigned", "completed", "removed") or m.assigned_at is None:
        raise conflict("not_engaged", "This expert was never assigned to the project")
    start, end = calendar.bounds(week)
    if m.assigned_at >= end or (m.ended_at is not None and m.ended_at < start):
        raise conflict("outside_engagement", f"The week of {week} does not overlap this engagement")
    terms = terms_for_week(m, week)
    if terms is None:
        raise conflict("no_terms", "No accepted engagement terms for that week")
    existing = db.scalar(select(WorkRecord).where(WorkRecord.membership_id == m.id, WorkRecord.week_start == week))
    if existing is not None:
        raise conflict("already_recorded", f"Work for the week of {week} is already recorded ({existing.source}, {existing.status})")
    p = m.project
    rec = WorkRecord(membership_id=m.id, expert_id=m.expert_id, project_id=m.project_id, week_start=week, minutes=minutes,
                     units=units, rate=terms.rate, currency=terms.currency, rate_unit=terms.rate_unit,
                     terms_version=terms.version, amount=amount_for(minutes, units, terms.rate, terms.rate_unit),
                     payment_frequency=p.payment_frequency, monthly_cutoff_day=p.monthly_cutoff_day if p.payment_frequency == "monthly" else None,
                     source=source, external_ref=external_ref, provenance=provenance, note=note[:2000], created_by=actor.id)
    db.add(rec)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="work_record", entity_id=rec.id, expert_id=m.expert_id,
                 action="work_recorded", meta={"source": source, "week_start": week.isoformat(), "amount": str(rec.amount),
                                               "currency": rec.currency})
    return rec


def record_manual(db: Session, membership_id: uuid.UUID, week: date, minutes: int | None, units: int | None, note: str, actor: User) -> WorkRecord:
    m = get_locked(db, ProjectMembership, membership_id)
    if m is None:
        raise not_found("Membership")
    return _create(db, m, week, minutes, units, "manual", None,
                   {"entered_by": str(actor.id), "entered_at": clock.now().isoformat(), "simulated": False}, note, actor)


def import_week(db: Session, week: date, actor: User, where=None) -> dict:
    """Pull one week from the task platform for every membership assigned during it (limited to the caller's projects
    by `where`). Idempotent: weeks already recorded (from any source) are skipped, and missing data is reported, not
    stored as zero."""
    provider = get_provider()
    start, end = calendar.bounds(week)
    stmt = select(ProjectMembership).where(ProjectMembership.assigned_at.is_not(None), ProjectMembership.assigned_at < end,
                                           (ProjectMembership.ended_at.is_(None)) | (ProjectMembership.ended_at >= start))
    if where is not None:
        stmt = stmt.where(where)
    ms = db.scalars(stmt).all()
    created, skipped, unavailable, failed = [], [], [], []
    for m in ms:
        if db.scalar(select(WorkRecord.id).where(WorkRecord.membership_id == m.id, WorkRecord.week_start == week)):
            skipped.append(str(m.id))
            continue
        ext = provider.fetch_week(m.id, week)
        if ext is None:
            unavailable.append(str(m.id))
            continue
        terms = terms_for_week(m, week)
        if terms is None:
            unavailable.append(str(m.id))
            continue
        # One membership's problem (unsupported rate unit, a concurrent manual entry) is reported, not fatal.
        try:
            with db.begin_nested():
                # The task platform reports accepted tasks; its time figures are not verified hours. Hourly records
                # from it therefore need ops to confirm the hours before approval.
                rec = _create(db, m, week, ext.minutes, ext.units, provider.name, ext.external_ref,
                              {"provider": provider.name, "simulated": ext.simulated, "fetched_at": clock.now().isoformat(),
                               "quality_score": ext.quality_score, "hours_verified": False},
                              "Imported from the (simulated) task platform", actor)
        except IntegrityError:
            skipped.append(str(m.id))
            continue
        except DomainError as exc:
            failed.append({"membership_id": str(m.id), "code": exc.code, "message": exc.message})
            continue
        created.append(str(rec.id))
        if ext.quality_score is not None:
            db.add(PerformanceFeedback(membership_id=m.id, expert_id=m.expert_id, project_id=m.project_id, week_start=week,
                                       quality_score=ext.quality_score, source=provider.name, status="draft",
                                       provenance={"provider": provider.name, "simulated": ext.simulated, "external_ref": ext.external_ref},
                                       comments="Quality score from the simulated task platform", created_by=actor.id))
    return {"week_start": week.isoformat(), "provider": provider.name, "simulated": True, "created": len(created),
            "already_recorded": len(skipped), "unavailable": len(unavailable), "failed": failed}


def hours_unverified(rec: WorkRecord) -> bool:
    """Hourly task-platform records need a person to confirm the hours. Imports made before this flag existed carry no
    flag at all; they are treated as unverified too. Manual records were entered by ops and are exempt."""
    return rec.rate_unit == "hour" and rec.source != "manual" and (rec.provenance or {}).get("hours_verified") is not True


def decide(db: Session, record_id: uuid.UUID, approve: bool, reason: str | None, actor: User,
           confirm_hours: bool = False) -> WorkRecord:
    rec = get_locked(db, WorkRecord, record_id)
    if rec is None:
        raise not_found("Work record")
    if rec.status != "submitted":
        raise conflict("already_decided", f"This record is already {rec.status}")
    if rec.created_by == actor.id:
        raise DomainError("self_approval", "Someone other than the person who entered this record must approve it", 403)
    if not approve and not (reason or "").strip():
        raise DomainError("reason_required", "Give a reason for rejecting", 422)
    if approve and hours_unverified(rec):
        if not confirm_hours:
            raise conflict("hours_unverified", "These hours come from the task platform and aren't verified. Check them "
                           "against the engagement (or correct them), then confirm the hours to approve.")
        rec.provenance = {**rec.provenance, "hours_verified": True, "hours_confirmed_by": str(actor.id),
                          "hours_confirmed_at": clock.now().isoformat()}
    rec.status = "approved" if approve else "rejected"
    rec.decided_by, rec.decided_at, rec.decision_reason = actor.id, clock.now(), reason
    audit.record(db, actor_id=actor.id, entity_type="work_record", entity_id=rec.id, expert_id=rec.expert_id,
                 action="work_record_" + rec.status, from_state="submitted", to_state=rec.status, reason=reason)
    return rec


def correct(db: Session, record_id: uuid.UUID, minutes: int | None, units: int | None, reason: str, actor: User) -> WorkRecord:
    """Submitted or rejected records can be corrected (with a reason); a corrected rejected record goes back to
    'submitted' and needs a fresh approval. Approved records are never edited."""
    rec = get_locked(db, WorkRecord, record_id)
    if rec is None:
        raise not_found("Work record")
    if rec.status not in ("submitted", "rejected"):
        raise conflict("not_editable", "Only records waiting for approval or rejected can be corrected")
    if rec.status == "rejected":
        rec.status, rec.decided_by, rec.decided_at = "submitted", None, None
    before = {"minutes": rec.minutes, "units": rec.units, "amount": str(rec.amount)}
    rec.minutes, rec.units = minutes, units
    rec.amount = amount_for(minutes, units, rec.rate, rec.rate_unit)
    rec.created_by = actor.id  # the corrector now counts as the entrant for the four-eyes rule
    audit.record(db, actor_id=actor.id, entity_type="work_record", entity_id=rec.id, expert_id=rec.expert_id,
                 action="work_record_corrected", reason=reason, meta={"before": before, "after": {"minutes": minutes, "units": units, "amount": str(rec.amount)}})
    return rec


# --- Payment periods and payouts ------------------------------------------------------------------------------

def period_of(rec: WorkRecord) -> tuple[str, date]:
    """(period key, the last local date included). Monthly: a week belongs to the month whose cutoff day falls on or
    after the week's Friday; later weeks roll into the following month."""
    friday = rec.week_start + timedelta(days=6)
    if rec.payment_frequency == "on_acceptance":
        # Paid once the record is approved (accepted work): its own period, payable from the day of approval.
        decided = calendar.local(rec.decided_at).date() if rec.decided_at else friday
        return f"accepted:{rec.week_start.isoformat()}:{rec.id}", decided - timedelta(days=1)
    if rec.payment_frequency == "weekly":
        return f"week:{rec.week_start.isoformat()}", friday
    cutoff = rec.monthly_cutoff_day or 28
    y, mth = friday.year, friday.month
    if friday.day > cutoff:
        y, mth = (y + 1, 1) if mth == 12 else (y, mth + 1)
    return f"month:{y:04d}-{mth:02d}", date(y, mth, cutoff)


def prepare_payouts(db: Session, actor: User, as_of: datetime | None = None) -> list[Payout]:
    """Batch approved, unbatched records whose payment period has closed. Each run makes one payout per expert,
    currency, frequency and period. A record approved after its period was already paid out goes into a later run,
    as an additional payout for the same period key; it keeps its own work week."""
    today = calendar.local(as_of or clock.now()).date()
    batched = select(PayoutItem.work_record_id)
    recs = db.scalars(select(WorkRecord).where(WorkRecord.status == "approved", WorkRecord.id.not_in(batched))
                      .order_by(WorkRecord.week_start).with_for_update(skip_locked=True)).all()
    groups: dict[tuple, list[WorkRecord]] = {}
    for r in recs:
        key, last_day = period_of(r)
        if today <= last_day:
            continue  # period still open
        groups.setdefault((r.expert_id, r.currency, r.payment_frequency, key), []).append(r)
    out = []
    for (eid, cur, freq, key), rs in groups.items():
        p = Payout(expert_id=eid, currency=cur, frequency=freq, period_key=key, amount=_q(sum((r.amount for r in rs), Decimal(0))),
                   status="pending", prepared_by=actor.id)
        db.add(p)
        db.flush()
        for r in rs:
            db.add(PayoutItem(payout_id=p.id, work_record_id=r.id, amount=r.amount))
        audit.record(db, actor_id=actor.id, entity_type="payout", entity_id=p.id, expert_id=eid, action="payout_prepared",
                     meta={"currency": cur, "amount": str(p.amount), "period": key, "records": len(rs)})
        out.append(p)
    db.flush()
    return out


def advance_payout(db: Session, payout_id: uuid.UUID, target: str, reference: str | None, actor: User) -> Payout:
    p = get_locked(db, Payout, payout_id)
    if p is None:
        raise not_found("Payout")
    if PAYOUT_FLOW.get(p.status) != target:
        raise conflict("invalid_transition", f"A {p.status} payout can't move to {target}")
    now = clock.now()
    if target == "approved":
        if p.prepared_by == actor.id:
            raise DomainError("self_approval", "Someone other than the preparer must authorise a payout", 403)
        p.approved_by, p.approved_at = actor.id, now
    elif target == "processing":
        p.processing_at = now
    else:
        if not (reference or "").strip():
            raise DomainError("reference_required", "Record the external payment reference (no bank details)", 422)
        p.paid_at, p.payment_reference = now, reference.strip()[:120]
        e = db.get(ExpertProfile, p.expert_id)
        notify(db, e.user_id, "payout_paid", f"Payment sent: {p.currency} {p.amount}", f"Period {p.period_key}", "/expert/earnings")
    prev, p.status = p.status, target
    audit.record(db, actor_id=actor.id, entity_type="payout", entity_id=p.id, expert_id=p.expert_id, action="payout_" + target,
                 from_state=prev, to_state=target)
    return p


# --- Views ----------------------------------------------------------------------------------------------------

def record_payment_status(db: Session, rec: WorkRecord) -> str:
    if rec.status != "approved":
        return "awaiting_approval" if rec.status == "submitted" else "rejected"
    p = db.scalar(select(Payout).join(PayoutItem, PayoutItem.payout_id == Payout.id).where(PayoutItem.work_record_id == rec.id))
    return "pending" if p is None else ("pending" if p.status == "pending" else p.status)


def record_out(db: Session, r: WorkRecord) -> dict:
    period, _ = period_of(r)
    return {"id": str(r.id), "membership_id": str(r.membership_id), "project_id": str(r.project_id),
            "project_name": db.get(Project, r.project_id).name, "week_start": r.week_start.isoformat(), "minutes": r.minutes,
            "units": r.units, "rate": str(r.rate), "currency": r.currency, "rate_unit": r.rate_unit, "terms_version": r.terms_version,
            "amount": str(r.amount), "payment_frequency": r.payment_frequency, "period": period, "source": r.source,
            "simulated": bool(r.provenance.get("simulated")), "provenance": r.provenance, "status": r.status,
            "payment_status": record_payment_status(db, r), "note": r.note, "decision_reason": r.decision_reason,
            "hours_unverified": hours_unverified(r)}


def payout_out(p: Payout) -> dict:
    return {"id": str(p.id), "currency": p.currency, "frequency": p.frequency, "period": p.period_key, "amount": str(p.amount),
            "status": p.status, "approved_at": p.approved_at.isoformat() if p.approved_at else None,
            "paid_at": p.paid_at.isoformat() if p.paid_at else None, "payment_reference": p.payment_reference}


def expert_summary(db: Session, e: ExpertProfile) -> dict:
    """Per-currency totals by payment state. With no records at all, earnings are 'unavailable', not zero."""
    recs = db.scalars(select(WorkRecord).where(WorkRecord.expert_id == e.id, WorkRecord.status != "rejected")).all()
    if not recs:
        return {"available": False, "reason": "No work has been recorded for you yet"}
    by: dict[str, dict[str, Decimal]] = {}
    for r in recs:
        st = record_payment_status(db, r)
        cur = by.setdefault(r.currency, {k: Decimal(0) for k in ("awaiting_approval", "pending", "approved", "processing", "paid")})
        cur[st] += r.amount
    return {"available": True, "by_currency": {c: {k: str(_q(v)) for k, v in d.items()} for c, d in by.items()},
            "simulated_included": any(r.provenance.get("simulated") for r in recs)}


def expert_view(db: Session, e: ExpertProfile) -> dict:
    recs = db.scalars(select(WorkRecord).where(WorkRecord.expert_id == e.id).order_by(WorkRecord.week_start.desc())).all()
    payouts = db.scalars(select(Payout).where(Payout.expert_id == e.id).order_by(Payout.created_at.desc())).all()
    fb = db.scalars(select(PerformanceFeedback).where(PerformanceFeedback.expert_id == e.id, PerformanceFeedback.status == "published",
                                                      PerformanceFeedback.visible_to_expert.is_(True))
                    .order_by(PerformanceFeedback.created_at.desc())).all()
    # Weeks with an engagement but no record are listed as 'not reported' rather than shown as zero.
    ms = db.scalars(select(ProjectMembership).where(ProjectMembership.expert_id == e.id, ProjectMembership.assigned_at.is_not(None))).all()
    have = {(r.membership_id, r.week_start) for r in recs}
    missing = []
    cur = calendar.current_week()
    for m in ms:
        first = calendar.week_start_for(m.assigned_at)
        last = min(cur - timedelta(days=7), calendar.week_start_for(m.ended_at) if m.ended_at else cur)
        w = max(first, cur - timedelta(weeks=6))
        while w <= last:
            if (m.id, w) not in have:
                missing.append({"project_name": m.project.name, "week_start": w.isoformat()})
            w += timedelta(days=7)
    payment_policies = {}
    for m in ms:
        p = m.project
        payment_policies[p.name] = {"frequency": p.payment_frequency, "monthly_cutoff_day": p.monthly_cutoff_day if p.payment_frequency == "monthly" else None}
    return {"summary": expert_summary(db, e), "records": [record_out(db, r) for r in recs], "not_reported": missing,
            "payouts": [payout_out(p) for p in payouts], "payment_policies": payment_policies,
            "feedback": [{"project_name": db.get(Project, f.project_id).name, "week_start": f.week_start.isoformat() if f.week_start else None,
                          "rating": f.rating, "quality_score": f.quality_score, "comments": f.comments, "source": f.source,
                          "simulated": bool(f.provenance.get("simulated"))} for f in fb]}


def add_feedback(db: Session, membership_id: uuid.UUID, week: date | None, rating: int | None, comments: str, visible: bool,
                 actor: User) -> PerformanceFeedback:
    m = db.get(ProjectMembership, membership_id)
    if m is None or m.assigned_at is None:
        raise not_found("Engagement")
    f = PerformanceFeedback(membership_id=m.id, expert_id=m.expert_id, project_id=m.project_id, week_start=week, rating=rating,
                            comments=comments, source="ops", provenance={"entered_by": str(actor.id)}, status="draft",
                            visible_to_expert=visible, created_by=actor.id)
    db.add(f)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="performance_feedback", entity_id=f.id, expert_id=m.expert_id, action="feedback_added")
    return f


def publish_feedback(db: Session, feedback_id: uuid.UUID, actor: User) -> PerformanceFeedback:
    f = get_locked(db, PerformanceFeedback, feedback_id)
    if f is None:
        raise not_found("Feedback")
    if f.status == "published":
        raise conflict("already_published", "Already published")
    f.status, f.published_by = "published", actor.id
    audit.record(db, actor_id=actor.id, entity_type="performance_feedback", entity_id=f.id, expert_id=f.expert_id, action="feedback_published")
    if f.visible_to_expert:
        notify(db, db.get(ExpertProfile, f.expert_id).user_id, "performance_feedback", "New feedback on your work", "", "/expert/earnings")
    return f
