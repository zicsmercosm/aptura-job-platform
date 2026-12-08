"""Proposal form schema. Structure only: typed fields, enums and limits. No code, SQL, HTML, regular expressions or
free-form validation expressions are accepted, so a form (hand-written or AI-drafted) can't execute anything."""
import uuid
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
FieldType = Literal["short_text", "long_text", "single_select", "multi_select", "numeric", "url", "file"]
# File fields reuse the practical-assessment upload rules (allowlist, size limit, content check, private storage).
FileType = Literal["pdf", "docx", "xlsx", "pptx", "csv", "txt", "md", "png", "jpg", "zip"]
# Allowlisted profile fields a form may prefill (never contact details beyond the public profile, never documents).
Prefill = Literal["full_name", "headline", "country", "years_experience", "linkedin_url", "skills"]
PREFILL_TYPES = {"full_name": {"short_text"}, "headline": {"short_text", "long_text"}, "country": {"short_text"},
                 "years_experience": {"numeric"}, "linkedin_url": {"url"}, "skills": {"short_text", "long_text"}}


class OptionIn(BaseModel):
    model_config = {"extra": "forbid"}
    id: Slug
    text: str = Field(min_length=1, max_length=300)


class FieldIn(BaseModel):
    model_config = {"extra": "forbid"}
    id: Slug
    type: FieldType
    label: str = Field(min_length=3, max_length=300)
    help: str = Field("", max_length=1000)
    required: bool = False
    options: list[OptionIn] = Field(default_factory=list, max_length=30)
    min: float | None = None
    max: float | None = None
    max_words: int | None = Field(None, ge=10, le=5000)
    prefill: Prefill | None = None
    allowed_types: list[FileType] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _check(self):
        if self.type in ("single_select", "multi_select"):
            if len(self.options) < 2:
                raise ValueError(f"Field {self.id}: needs at least two options")
            if len({o.id for o in self.options}) != len(self.options):
                raise ValueError(f"Field {self.id}: option ids must be unique")
        elif self.options:
            raise ValueError(f"Field {self.id}: only select fields have options")
        if self.type != "numeric" and (self.min is not None or self.max is not None):
            raise ValueError(f"Field {self.id}: min and max apply to numeric fields only")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"Field {self.id}: min is greater than max")
        if self.max_words is not None and self.type not in ("short_text", "long_text"):
            raise ValueError(f"Field {self.id}: a word limit applies to text fields only")
        if self.allowed_types and self.type != "file":
            raise ValueError(f"Field {self.id}: allowed file types apply to file fields only")
        if self.type == "file" and self.prefill:
            raise ValueError(f"Field {self.id}: a file field can't be prefilled")
        if self.prefill and self.type not in PREFILL_TYPES[self.prefill]:
            raise ValueError(f"Field {self.id}: '{self.prefill}' can't prefill a {self.type} field")
        return self


class SectionIn(BaseModel):
    model_config = {"extra": "forbid"}
    id: Slug
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=2000)
    fields: list[FieldIn] = Field(min_length=1, max_length=30)


class RoleIn(BaseModel):
    model_config = {"extra": "forbid"}
    id: Slug
    label: str = Field(min_length=2, max_length=80)
    # Role-specific qualification: a valid pass on each of these published assessment versions.
    required_assessment_version_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)


class CategoryIn(BaseModel):
    model_config = {"extra": "forbid"}
    id: Slug
    label: str = Field(min_length=2, max_length=80)
    quota: int | None = Field(None, ge=1, le=1000)  # max submitted + accepted proposals in this category


class DeclarationIn(BaseModel):
    model_config = {"extra": "forbid"}
    id: Slug
    text: str = Field(min_length=10, max_length=500)


class PolicyIn(BaseModel):
    model_config = {"extra": "forbid"}
    rules: dict[str, Any] = Field(default_factory=dict)  # checked by the compliance policy service
    declarations: list[DeclarationIn] = Field(default_factory=list, max_length=5)


class ExampleIn(BaseModel):
    model_config = {"extra": "forbid"}
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


class GuidanceIn(BaseModel):
    """Candidate-facing guidance written and approved by ops. Shown beside every step of the form and given to the
    support assistant as approved text. No AI-generated, candidate-specific sample answers."""
    model_config = {"extra": "forbid"}
    purpose: str = Field("", max_length=2000)
    deliverables: list[Annotated[str, StringConstraints(min_length=1, max_length=300)]] = Field(default_factory=list, max_length=15)
    submission_requirements: list[Annotated[str, StringConstraints(min_length=1, max_length=300)]] = Field(default_factory=list, max_length=15)
    examples: list[ExampleIn] = Field(default_factory=list, max_length=5)
    permitted_tools: str = Field("", max_length=1000)
    deadline: date | None = None


class FormIn(BaseModel):
    model_config = {"extra": "forbid"}
    title: str = Field(min_length=3, max_length=200)
    instructions: str = Field("", max_length=8000)
    sections: list[SectionIn] = Field(min_length=1, max_length=10)
    roles: list[RoleIn] = Field(min_length=1, max_length=5)
    categories: list[CategoryIn] = Field(default_factory=list, max_length=20)
    max_open_per_expert: int = Field(2, ge=1, le=5)
    policy: PolicyIn = Field(default_factory=PolicyIn)
    guidance: GuidanceIn = Field(default_factory=GuidanceIn)

    @model_validator(mode="after")
    def _unique(self):
        for label, ids in (("Section", [s.id for s in self.sections]),
                           ("Field", [f.id for s in self.sections for f in s.fields]),
                           ("Role", [r.id for r in self.roles]), ("Category", [c.id for c in self.categories])):
            if len(ids) != len(set(ids)):
                raise ValueError(f"{label} ids must be unique")
        return self


class StartIn(BaseModel):
    role: str = Field(min_length=1, max_length=40)
    category: str | None = Field(None, max_length=40)


Answer = str | list[str] | float | int | None


class DraftIn(BaseModel):
    answers: dict[str, Answer]


class SubmitIn(BaseModel):
    answers: dict[str, Answer] | None = None  # None: submit the saved draft
    # Room for every platform, project and form declaration together (policy.MAX_PROJECT_DECLARATIONS and the form's
    # own limit), so a complete set of required declarations always fits.
    declarations: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=200)


class DecideIn(BaseModel):
    outcome: Literal["accepted", "rejected"]
    reason: str = Field("", max_length=2000)
