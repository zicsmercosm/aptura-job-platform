import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator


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
    applicant_count: int | None = None
    my_application: dict | None = None
