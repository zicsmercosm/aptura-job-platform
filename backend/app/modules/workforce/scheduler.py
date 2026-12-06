"""Idempotent recurring jobs, run by the worker every minute locally and by EventBridge Scheduler in AWS.

Each job claims a (job, period key) row in scheduled_runs inside the same transaction as its effects, so a job runs
once per period however often run_due is called, and a crashed run leaves no claim behind.

Demo without changing the system clock:
    python -m app.modules.workforce.scheduler --at 2026-12-11T09:00:00Z
runs everything that would be due at that instant (the clock is overridden for this process only)."""
import argparse
import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.modules.experts.models import ExpertProfile
from app.modules.notifications.service import notify
from app.modules.workforce import calendar, service, staffing
from app.modules.workforce.models import ScheduledRun, WeeklyAvailability

log = logging.getLogger("scheduler")
# Day index within the operational week (Saturday = 0) on which each prompt phase becomes due.
PHASES = (("availability_prompt", 4), ("availability_reminder", 5), ("availability_urgent", 6))


def claim(db: Session, job: str, key: str, result: dict | None = None) -> bool:
    res = db.execute(insert(ScheduledRun).values(id=uuid.uuid4(), job=job, period_key=key, ran_at=clock.now(),
                                                 result=result or {})
                     .on_conflict_do_nothing(constraint="uq_scheduled_run").returning(ScheduledRun.id))
    return res.scalar() is not None


def _set_result(db: Session, job: str, key: str, result: dict) -> None:
    row = db.scalar(select(ScheduledRun).where(ScheduledRun.job == job, ScheduledRun.period_key == key))
    row.result = result


def _unconfirmed_experts(db: Session, week) -> list[ExpertProfile]:
    confirmed = select(WeeklyAvailability.expert_id).where(WeeklyAvailability.week_start == week,
                                                           WeeklyAvailability.source.like("confirmed_%"))
    return list(db.scalars(select(ExpertProfile).where(ExpertProfile.profile_confirmed_at.is_not(None),
                                                       ExpertProfile.id.not_in(confirmed))).all())


def _availability_prompts(db: Session, now: datetime) -> list[dict]:
    day = (calendar.local(now).weekday() - calendar.SATURDAY) % 7
    week = calendar.next_week(now)
    due = [(job, i) for job, i in PHASES if day >= i]
    newly = [job for job, _ in due if claim(db, job, week.isoformat())]
    if not newly:
        return []
    service.ensure_recurring(db, week)
    latest = newly[-1]  # on catch-up, send only the most urgent notice rather than three at once
    title = {"availability_prompt": "Confirm your availability for next week",
             "availability_reminder": "Reminder: confirm next week's availability",
             "availability_urgent": "Confirm today: next week's availability"}[latest]
    experts = _unconfirmed_experts(db, week)
    for e in experts:
        notify(db, e.user_id, latest, title, f"Week starting Saturday {week:%d %b}. Same, more or fewer hours?", "/expert")
    result = {"week_start": week.isoformat(), "notified": len(experts), "skipped_phases": newly[:-1]}
    _set_result(db, latest, week.isoformat(), result)
    return [{"job": j, **({"result": result} if j == latest else {"result": "superseded"})} for j in newly]


def _rollover(db: Session, now: datetime) -> list[dict]:
    week = calendar.current_week(now)
    if not claim(db, "week_rollover", week.isoformat()):
        return []
    result = {"week_start": week.isoformat(), **service.carry_forward(db, week)}
    _set_result(db, "week_rollover", week.isoformat(), result)
    return [{"job": "week_rollover", "result": result}]


def _profile_refresh(db: Session, now: datetime) -> list[dict]:
    s = get_settings()
    cutoff = now - timedelta(days=s.profile_refresh_days)
    sent = 0
    for e in db.scalars(select(ExpertProfile).where(ExpertProfile.profile_confirmed_at.is_not(None),
                                                    ExpertProfile.profile_confirmed_at <= cutoff)).all():
        info = service.profile_refresh(e, now)
        due_at = datetime.fromisoformat(info["due_at"])
        cycle = (now - due_at).days // s.profile_refresh_reminder_days
        if claim(db, "profile_refresh", f"{e.id}:{due_at.date()}:{cycle}"):
            notify(db, e.user_id, "profile_refresh", "Is your profile still up to date?",
                   "Confirm it's unchanged, edit your skills or upload a new CV.", "/expert")
            sent += 1
    return [{"job": "profile_refresh", "result": {"reminded": sent}}] if sent else []


def run_due(db: Session, now: datetime | None = None) -> list[dict]:
    now = now or clock.now()
    ran = []
    ran += _rollover(db, now)
    ran += _availability_prompts(db, now)
    ran += _profile_refresh(db, now)
    expired = staffing.expire_offers(db, now)
    if expired:
        ran.append({"job": "expire_offers", "result": {"expired": expired}})
    return ran


def main() -> None:
    import app.core.models_registry  # noqa: F401
    from app.core.db import SessionLocal

    p = argparse.ArgumentParser(description="Run due scheduled jobs once")
    p.add_argument("--at", help="ISO-8601 instant to run as (demo); defaults to now")
    args = p.parse_args()
    if args.at:
        if get_settings().environment not in ("local", "test", "demo"):
            raise SystemExit("--at simulates time and writes to the database: only allowed in local, test and demo environments")
        at = datetime.fromisoformat(args.at.replace("Z", "+00:00"))
        if at.tzinfo is None:
            raise SystemExit("--at needs a timezone, e.g. 2026-12-11T09:00:00Z")
        clock.set_now(at)
    with SessionLocal() as db:
        ran = run_due(db)
        db.commit()
    for r in ran:
        print(r)
    print(f"{len(ran)} job(s) ran at {clock.now().isoformat()}")


if __name__ == "__main__":
    main()
