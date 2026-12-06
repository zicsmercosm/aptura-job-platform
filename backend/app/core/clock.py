"""Injectable clock so time-dependent rules (validity, expiry, weeks) are testable."""
from datetime import UTC, datetime

_override: datetime | None = None


def now() -> datetime:
    return _override or datetime.now(UTC)


def set_now(value: datetime | None) -> None:
    global _override
    _override = value
