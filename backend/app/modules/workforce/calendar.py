"""Operational week: Saturday 00:00 (inclusive) to the next Saturday 00:00 (exclusive) in the operational timezone.

Instants are UTC; boundaries are computed from local wall-clock midnight, so a week that crosses a DST change is
167 or 169 hours long rather than a fixed 168."""
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core import clock
from app.core.config import get_settings

SATURDAY = 5


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().operational_timezone)


def local(dt: datetime) -> datetime:
    return dt.astimezone(tz())


def week_start_for(dt: datetime) -> date:
    d = local(dt).date()
    return d - timedelta(days=(d.weekday() - SATURDAY) % 7)


def current_week(now: datetime | None = None) -> date:
    return week_start_for(now or clock.now())


def next_week(now: datetime | None = None) -> date:
    return current_week(now) + timedelta(days=7)


def is_week_start(d: date) -> bool:
    return d.weekday() == SATURDAY


def bounds(week_start: date) -> tuple[datetime, datetime]:
    """UTC [start, end) of the week."""
    z = tz()
    start = datetime.combine(week_start, time(0), tzinfo=z).astimezone(UTC)
    end = datetime.combine(week_start + timedelta(days=7), time(0), tzinfo=z).astimezone(UTC)
    return start, end


def prompt_phase(now: datetime | None = None) -> str:
    """Banner phase for next week's availability, from server time only: Wednesday prompt, Thursday reminder,
    Friday urgent; none from Saturday to Tuesday."""
    return {2: "prompt", 3: "reminder", 4: "urgent"}.get(local(now or clock.now()).weekday(), "none")
