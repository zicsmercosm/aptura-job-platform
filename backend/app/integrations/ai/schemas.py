"""Structured outputs the AI provider must return. Validated before anything is stored."""
from pydantic import BaseModel, Field


class EvidencedItem(BaseModel):
    name: str = Field(description="Canonical name, e.g. 'Python' or 'Clinical medicine'")
    evidence: str = Field(description="Short verbatim quote from the CV supporting this item")


class Education(BaseModel):
    degree: str
    institution: str | None = None
    year: str | None = None


class Employment(BaseModel):
    title: str
    organisation: str | None = None
    start: str | None = Field(None, description="YYYY or YYYY-MM as written; null if absent")
    end: str | None = Field(None, description="YYYY, YYYY-MM, 'present' or null")
    summary: str | None = None


class CvProfile(BaseModel):
    headline: str | None = Field(None, description="Professional title as supported by the CV")
    summary: str | None = Field(None, description="2-3 sentence neutral professional summary")
    years_experience: int | None = Field(None, description="Only if derivable from dates; never guess")
    skills: list[EvidencedItem] = []
    domains: list[EvidencedItem] = []
    education: list[Education] = []
    employment: list[Employment] = []


class CvFlag(BaseModel):
    kind: str = Field(description="e.g. date_conflict, unclear_role, missing_dates")
    detail: str


class CvAnalysis(BaseModel):
    seniority: str = Field(description="junior | mid | senior | principal | unknown")
    strengths: list[str] = []
    gaps: list[str] = Field([], description="Missing information useful for vetting, not judgements of the person")
    best_fit_domains: list[str] = []
    flags: list[CvFlag] = Field([], description="Factual conflicts to review. Employment gaps are NOT flags.")


class CvExtractionOutput(BaseModel):
    profile: CvProfile
    analysis: CvAnalysis


class CriterionScore(BaseModel):
    criterion: str
    score: int = Field(ge=0, le=100)
    evidence: str = Field(description="Quote from the answer supporting the score, or '' if none")


class GradeOutput(BaseModel):
    criteria: list[CriterionScore]
    feedback: str = Field(description="Constructive, candidate-safe feedback in 1-3 sentences")
