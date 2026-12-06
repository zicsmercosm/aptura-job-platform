import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Option(BaseModel):
    id: str = Field(min_length=1, max_length=20)
    text: str = Field(min_length=1, max_length=500)


class Criterion(BaseModel):
    criterion: str = Field(min_length=1, max_length=120)
    weight: float = Field(1, gt=0, le=100)
    guidance: str = Field("", max_length=1000)


class Question(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    type: Literal["mcq", "multi_select", "short_text", "long_text"]
    prompt: str = Field(min_length=3, max_length=4000)
    points: float = Field(1, gt=0, le=100)
    options: list[Option] = []
    correct: list[str] = []
    rubric: list[Criterion] = []
    max_words: int | None = Field(None, ge=10, le=5000)

    @model_validator(mode="after")
    def _check(self):
        if self.type in ("mcq", "multi_select"):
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


class VersionIn(BaseModel):
    instructions: str = Field("", max_length=4000)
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


class VersionSummary(BaseModel):
    id: uuid.UUID
    version: int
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
    answers: dict[str, str | list[str]]
