import uuid
from datetime import datetime
from decimal import Decimal
from functools import cache
from zoneinfo import available_timezones

from pydantic import BaseModel, Field, HttpUrl, field_validator

from app.integrations.ai.schemas import Education, Employment


@cache
def _time_zones() -> dict[str, str]:
    """Lower-case name -> canonical IANA name, so 'europe/london' is stored as 'Europe/London' (as the form does)."""
    return {z.lower(): z for z in available_timezones()}


def canonical_timezone(v: str) -> str:
    """Canonical IANA name or a 422 DomainError (shared by profile and account settings)."""
    from app.core.errors import DomainError

    if (canonical := _time_zones().get(v.strip().lower())) is None:
        raise DomainError("invalid_timezone", "Use a time zone name such as Europe/London or America/New_York", 422)
    return canonical


class EvidencedIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    evidence: str | None = Field(None, max_length=500)


class ProfileIn(BaseModel):
    """Saving the profile confirms it: a new profile version is created and re-indexed."""

    full_name: str = Field(min_length=2, max_length=200)
    phone: str | None = Field(None, max_length=40)
    country: str | None = Field(None, max_length=80)
    timezone: str | None = Field(None, max_length=64)
    linkedin_url: HttpUrl | None = None
    headline: str | None = Field(None, max_length=200)
    summary: str | None = Field(None, max_length=3000)
    years_experience: int | None = Field(None, ge=0, le=70)
    hourly_rate_expectation: Decimal | None = Field(None, ge=0, le=10000, decimal_places=2)
    weekly_availability_hours: int | None = Field(None, ge=0, le=80)
    skills: list[EvidencedIn] = Field(default_factory=list, max_length=60)
    domains: list[EvidencedIn] = Field(default_factory=list, max_length=20)
    education: list[Education] = Field(default_factory=list, max_length=20)
    employment: list[Employment] = Field(default_factory=list, max_length=40)

    @field_validator("timezone")
    @classmethod
    def _known_time_zone(cls, v: str | None) -> str | None:
        # The same rule the web form applies, so neither side accepts a profile the other refuses.
        v = (v or "").strip() or None
        if v is None:
            return None
        if (canonical := _time_zones().get(v.lower())) is None:
            raise ValueError("use a time zone name such as Europe/London or America/New_York")
        return canonical


class EvidencedOut(BaseModel):
    name: str
    evidence: str | None
    source: str | None = None


class DocumentOut(BaseModel):
    id: uuid.UUID
    kind: str
    filename: str
    processing_status: str
    processing_error: str | None
    created_at: datetime


class ExtractionOut(BaseModel):
    source: str  # ai | fixture | keyword
    source_label: str
    model_id: str | None
    profile: dict
    analysis: dict | None
    created_at: datetime


class ProfileOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    phone: str | None
    country: str | None
    timezone: str | None
    linkedin_url: str | None
    headline: str | None
    summary: str | None
    years_experience: int | None
    hourly_rate_expectation: Decimal | None
    weekly_availability_hours: int | None
    skills: list[EvidencedOut]
    domains: list[EvidencedOut]
    education: list[dict]
    employment: list[dict]
    profile_version: int
    profile_confirmed_at: datetime | None
    cv: DocumentOut | None
    extraction: ExtractionOut | None


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    project_id: uuid.UUID | None = None  # the project the note is for (defaults to the selected project)
