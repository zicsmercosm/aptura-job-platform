import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class JobDetails(BaseModel):
    """Structured job description. Every field is optional; ops fill in what is established. Compensation and payment
    schedule are advertised terms, not an offer: offered or accepted rates live on offers and engagement terms."""
    model_config = {"extra": "forbid"}
    overview: str = Field("", max_length=4000)
    project_context: str = Field("", max_length=3000)
    responsibilities: list[str] = Field(default_factory=list, max_length=15)
    mandatory_qualifications: list[str] = Field(default_factory=list, max_length=15)
    preferred_qualifications: list[str] = Field(default_factory=list, max_length=15)
    commitment: str = Field("", max_length=400)
    compensation_note: str = Field("", max_length=600)
    payment_schedule: str = Field("", max_length=400)
    # Recruitment and onboarding steps, in order: up to 10 assessments, 5 interviews and the fixed platform steps.
    process: list[str] = Field(default_factory=list, max_length=20)
    # Set when any text came from the AI draft. Publishing then needs a person to tick "reviewed" (and an edit after
    # review keeps it ticked only if ops re-tick it: the editor clears it whenever AI text is applied again).
    ai_assisted: bool = False
    human_reviewed: bool = False

    @model_validator(mode="after")
    def _trim(self):
        for k in ("responsibilities", "mandatory_qualifications", "preferred_qualifications", "process"):
            setattr(self, k, [x.strip()[:300] for x in getattr(self, k) if x.strip()])
        return self


class JobIn(BaseModel):
    job_type: Literal["project", "evergreen"]
    project_id: uuid.UUID | None = None
    pool_id: uuid.UUID | None = None
    title: str = Field(min_length=3, max_length=200)
    summary: str = Field("", max_length=400)
    description: str = Field("", max_length=20000)
    requirements: list[str] = Field(default_factory=list, max_length=30)
    skills: list[str] = Field(default_factory=list, max_length=30)
    domain: str | None = Field(None, max_length=100)
    pay_min: Decimal | None = Field(None, ge=0)
    pay_max: Decimal | None = Field(None, ge=0)
    pay_unit: Literal["hour", "task", "week", "month"] = "hour"
    currency: str = Field("USD", min_length=3, max_length=3)
    location: str = Field("Remote", max_length=100)
    weekly_hours: str | None = Field(None, max_length=40)
    assessment_version_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    # Published interview versions. None keeps the current list on an update.
    interview_version_ids: list[uuid.UUID] | None = Field(None, max_length=5)
    details: JobDetails | None = None
    visibility: Literal["public", "internal", "invite_only"] = "public"

    @model_validator(mode="after")
    def _check(self):
        if self.job_type == "project" and not self.project_id:
            raise ValueError("A project job must reference a project")
        if self.job_type == "evergreen" and self.project_id:
            raise ValueError("An evergreen job has no project")
        if self.pay_min is not None and self.pay_max is not None and self.pay_max < self.pay_min:
            raise ValueError("pay_max must be at least pay_min")
        return self


class StepOut(BaseModel):
    version_id: uuid.UUID
    assessment_id: uuid.UUID
    name: str
    kind: str
    version: int
    question_count: int
    time_limit_minutes: int | None
    passing_score: int
    max_attempts: int
    carried_over: bool = False  # for the signed-in expert: a valid pass already covers this step


class JobOut(BaseModel):
    id: uuid.UUID
    job_type: str
    project_id: uuid.UUID | None
    project_name: str | None
    pool_id: uuid.UUID | None
    pool_name: str | None
    title: str
    summary: str
    description: str
    requirements: list[str]
    skills: list[str]
    domain: str | None
    pay_min: Decimal | None
    pay_max: Decimal | None
    pay_unit: str
    currency: str
    location: str
    weekly_hours: str | None
    status: str
    visibility: str = "public"
    published_at: datetime | None
    steps: list[StepOut]
    interview_steps: list[dict] = []
    details: dict = {}
    applicant_count: int | None = None
    my_application: dict | None = None
    # Public job page only: whether the signed-in staff user may open this job in ops (its project is one they manage,
    # or it is an evergreen job and they hold talent.manage). Never true for experts or guests.
    can_manage: bool = False
