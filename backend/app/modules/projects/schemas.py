import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class ProjectIn(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    client_name: str | None = Field(None, max_length=160)
    description: str = Field("", max_length=20000)
    capacity: int = Field(5, ge=1, le=1000)
    mandatory_skills: list[str] = Field(default_factory=list, max_length=20)
    preferred_skills: list[str] = Field(default_factory=list, max_length=30)
    domains: list[str] = Field(default_factory=list, max_length=10)
    min_years_experience: int | None = Field(None, ge=0, le=50)
    default_rate: Decimal | None = Field(None, ge=0)
    currency: str = Field("USD", min_length=3, max_length=3)
    weekly_hours: int | None = Field(None, ge=1, le=80)
    # "hour" or "task" (default_rate is then per accepted task). None keeps the current basis on an update (hour on create).
    pay_basis: Literal["hour", "task"] | None = None
    # Task-based: how long one task takes, as a range ops set (minutes).
    min_minutes_per_task: int | None = Field(None, ge=1, le=480)
    max_minutes_per_task: int | None = Field(None, ge=1, le=480)
    start_date: date | None = None
    end_date: date | None = None
    assessment_version_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)
    # Published interview versions required before assignment. None keeps the current list on an update.
    interview_version_ids: list[uuid.UUID] | None = Field(None, max_length=5)


class InviteIn(BaseModel):
    expert_id: uuid.UUID
    rate: Decimal = Field(ge=0)
    currency: str = Field("USD", min_length=3, max_length=3)
    weekly_hours: int | None = Field(None, ge=1, le=80)
    # How pay is calculated, separate from how often it is paid (the project's payment frequency).
    rate_unit: Literal["hour", "task", "fixed"] | None = None  # None: the project's pay basis
    role: str = Field("expert", max_length=64)
    notes: str = Field("", max_length=4000)


class EndIn(BaseModel):
    action: Literal["remove", "complete"]
    reason: str | None = Field(None, max_length=2000)
    rating: int | None = Field(None, ge=1, le=5)


class TermsOut(BaseModel):
    version: int
    role: str
    rate: Decimal
    currency: str
    rate_unit: str
    weekly_hours: int | None
    notes: str
    accepted_at: datetime | None


class BlockerOut(BaseModel):
    code: str
    message: str
    overridable: bool = False


class OverrideIn(BaseModel):
    """Admin-only: assign despite eligibility blockers. `messages` must be exactly the blocker messages the admin
    reviewed (they name the missing skills and the years required), so an edit between review and confirmation
    can't be covered by an override the admin never saw."""
    reason: str = Field(min_length=1, max_length=2000)
    messages: list[str] = Field(min_length=1, max_length=10)


class AssignIn(BaseModel):
    override: OverrideIn | None = None


class StepStatus(BaseModel):
    requirement_id: uuid.UUID
    name: str
    status: str
    carried_over: bool
    score: int | None = None


class MembershipOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str
    client_name: str | None
    expert_id: uuid.UUID
    expert_name: str
    status: str
    invited_at: datetime | None
    assigned_at: datetime | None
    ended_at: datetime | None
    end_reason: str | None
    terms: TermsOut | None
    steps: list[StepStatus]
    interview_steps: list[dict] = []
    blockers: list[BlockerOut]
    eligibility_override: dict | None = None
    credit: dict | None = None  # ops only: who brought the expert to this project (referral credit)


class ProjectOut(BaseModel):
    id: uuid.UUID
    name: str
    client_name: str | None
    description: str
    status: str
    capacity: int
    assigned_count: int
    mandatory_skills: list[str]
    preferred_skills: list[str]
    domains: list[str]
    min_years_experience: int | None
    default_rate: Decimal | None
    currency: str
    weekly_hours: int | None
    pay_basis: str = "hour"
    min_minutes_per_task: int | None = None
    max_minutes_per_task: int | None = None
    payment_frequency: str = "weekly"
    monthly_cutoff_day: int = 25
    start_date: date | None
    end_date: date | None
    assessments: list[dict]
    interviews: list[dict] = []
    memberships: list[MembershipOut] = []
