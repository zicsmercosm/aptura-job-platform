"""Task platform integration boundary. Aptura's real task platform is not rebuilt here: the only implementation is a
deterministic mock whose every output is labelled simulated."""
import hashlib
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class ExternalWeek:
    external_ref: str
    minutes: int
    units: int
    quality_score: int | None
    simulated: bool


class TaskPlatformProvider(Protocol):
    name: str

    def fetch_week(self, membership_id: uuid.UUID, week_start: date) -> ExternalWeek | None:
        """None means the platform has no data for that week (shown as unavailable, never as zero)."""


class MockTaskPlatformProvider:
    """Same inputs, same outputs. Roughly one membership-week in seven has no data, to exercise 'unavailable'."""

    name = "mock_task_platform"

    def fetch_week(self, membership_id: uuid.UUID, week_start: date) -> ExternalWeek | None:
        h = int(hashlib.sha256(f"{membership_id}:{week_start.isoformat()}".encode()).hexdigest(), 16)
        if h % 7 == 0:
            return None
        units = 10 + h % 41                     # 10-50 tasks
        minutes = units * (12 + (h >> 8) % 7)   # 12-18 minutes per task
        quality = 70 + (h >> 16) % 31           # 70-100
        return ExternalWeek(external_ref=f"mock:{membership_id}:{week_start.isoformat()}", minutes=minutes, units=units,
                            quality_score=quality, simulated=True)


def get_provider() -> TaskPlatformProvider:
    return MockTaskPlatformProvider()
