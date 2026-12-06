import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, model_validator


class Option(BaseModel):
    id: str = Field(min_length=1, max_length=20)
    text: str = Field(min_length=1, max_length=500)


class Criterion(BaseModel):
    criterion: str = Field(min_length=1, max_length=120)
    weight: float = Field(1, gt=0, le=100)
    guidance: str = Field("", max_length=1000)


# Deliverable file types a candidate may upload (extension -> accepted content types are sniffed on upload).
DELIVERABLE_TYPES = ("pdf", "docx", "xlsx", "pptx", "csv", "txt", "md", "json", "py", "ipynb", "zip", "png", "jpg")


class Question(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    type: Literal["mcq", "multi_select", "short_text", "long_text", "numeric", "url", "file"]
    prompt: str = Field(min_length=3, max_length=4000)
    points: float = Field(1, gt=0, le=100)
    required: bool = False
    options: list[Option] = []
    correct: list[str] = []
    rubric: list[Criterion] = []
    max_words: int | None = Field(None, ge=10, le=5000)
    correct_value: float | None = None  # numeric
    tolerance: float = Field(0, ge=0)  # numeric: absolute tolerance
    allowed_types: list[str] = []  # file: extensions; empty = all DELIVERABLE_TYPES

    @model_validator(mode="after")
    def _check(self):
        if self.type == "numeric":
            if self.correct_value is None:
                raise ValueError(f"Question {self.id}: numeric questions need a correct value")
        elif self.type == "file":
            bad = [t for t in self.allowed_types if t.lower().lstrip(".") not in DELIVERABLE_TYPES]
            if bad:
                raise ValueError(f"Question {self.id}: unsupported file types {bad}; allowed: {', '.join(DELIVERABLE_TYPES)}")
            self.allowed_types = [t.lower().lstrip(".") for t in self.allowed_types]
        elif self.type == "url":
            pass  # reviewed by a person (linked content is never fetched or sent to a model); rubric optional guidance
        elif self.type in ("mcq", "multi_select"):
            ids = {o.id for o in self.options}
            if len(self.options) < 2:
                raise ValueError(f"Question {self.id}: needs at least two options")
            if not self.correct or not set(self.correct) <= ids:
                raise ValueError(f"Question {self.id}: correct answers must be option ids")
            if self.type == "mcq" and len(self.correct) != 1:
                raise ValueError(f"Question {self.id}: single-choice questions have exactly one correct answer")
        elif not self.rubric:
            raise ValueError(f"Question {self.id}: written questions need a rubric")
        return self


class PolicyDeclaration(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    text: str = Field(min_length=10, max_length=500)


class Policy(BaseModel):
    permitted_tools: str = Field("", max_length=2000)
    confidentiality: str = Field("", max_length=2000)  # confidentiality, ownership and permitted use of submitted work
    adjustments: str = Field("", max_length=1000)  # how to ask for an adjustment or support
    # Assessment-level rules and extra declarations. Checked by the compliance policy service on publication: they can
    # add to, but never switch off, platform-mandatory safeguards.
    rules: dict[str, Any] = Field(default_factory=dict)
    declarations: list[PolicyDeclaration] = Field(default_factory=list, max_length=5)

    def is_empty(self) -> bool:
        return not (self.permitted_tools or self.confidentiality or self.adjustments or self.rules or self.declarations)


class VersionIn(BaseModel):
    instructions: str = Field("", max_length=8000)
    deliverables: list[str] = Field(default_factory=list, max_length=20)
    policy: Policy = Field(default_factory=Policy)
    questions: list[Question] = Field(min_length=1, max_length=50)
    passing_score: int = Field(70, ge=1, le=100)
    max_attempts: int = Field(2, ge=1, le=10)
    validity_days: int = Field(365, ge=1, le=3650)
    time_limit_minutes: int | None = Field(None, ge=1, le=480)
    auto_decide: bool = True

    @model_validator(mode="after")
    def _unique_ids(self):
        ids = [q.id for q in self.questions]
        if len(ids) != len(set(ids)):
            raise ValueError("Question ids must be unique")
        return self


class AssessmentIn(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    description: str = Field("", max_length=4000)
    skill_tags: list[str] = Field(default_factory=list, max_length=20)
    version: VersionIn
    draft: bool = False  # drafts are editable and can't be attached to jobs until published


class GenerateIn(BaseModel):
    """Inputs for an AI-drafted assessment. Ops review and edit the draft before publishing."""
    name: str | None = Field(None, min_length=3, max_length=200)  # same rule as a saved assessment
    project_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    skills: list[str] = Field(default_factory=list, max_length=20)
    task_type: str = Field("", max_length=200)  # e.g. "Evaluate model-written Python code"
    job_description: str = Field("", max_length=6000)
    kind: Literal["quiz", "written", "practical", "mixed"] = "mixed"
    question_count: int = Field(5, ge=2, le=12)


class PilotInviteIn(BaseModel):
    expert_id: uuid.UUID


class PilotFeedbackIn(BaseModel):
    clarity_rating: int = Field(ge=1, le=5)
    difficulty_rating: int = Field(ge=1, le=5)
    feedback: str = Field(min_length=10, max_length=4000)


class GrantIn(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)


class StartIn(BaseModel):
    acknowledge_policy: bool = False


class VersionSummary(BaseModel):
    id: uuid.UUID
    version: int
    status: str = "published"
    published_at: datetime | None = None
    generation: dict | None = None
    question_count: int
    passing_score: int
    max_attempts: int
    validity_days: int
    time_limit_minutes: int | None
    auto_decide: bool
    created_at: datetime


class AssessmentOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    kind: str
    skill_tags: list[str]
    latest: VersionSummary | None
    versions: list[VersionSummary]


class ReviewIn(BaseModel):
    outcome: Literal["passed", "failed"]
    final_score: int | None = Field(None, ge=0, le=100)
    reason: str | None = Field(None, max_length=2000)


class SubmitIn(BaseModel):
    # null is a blank answer (drafts can hold it); required-answer checks still apply in the service.
    answers: dict[str, str | list[str] | float | int | None]
    # Keys of the required declarations ticked. An attempt combines the platform's, the assessment's and every live
    # project's declarations (up to 5 each), so the cap is generous; each key is short and bounded.
    declarations: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=200)


class DraftIn(BaseModel):
    answers: dict[str, str | list[str] | float | int | None]
