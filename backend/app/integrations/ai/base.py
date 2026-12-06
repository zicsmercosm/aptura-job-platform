from dataclasses import dataclass, field
from typing import Protocol

from app.integrations.ai.schemas import CvExtractionOutput, GradeOutput


@dataclass
class ExtractionResult:
    output: CvExtractionOutput
    source: str  # ai | fixture
    model_id: str
    prompt_version: str
    usage: dict = field(default_factory=dict)


@dataclass
class GradeResult:
    output: GradeOutput
    source: str
    model_id: str
    usage: dict = field(default_factory=dict)


class AIProvider(Protocol):
    name: str
    embedding_model_id: str

    def extract_cv(self, text: str) -> ExtractionResult | None:
        """None means 'no trustworthy extraction available' (e.g. unknown CV in fixture mode)."""

    def grade_answer(self, question: str, rubric: list[dict], answer: str) -> GradeResult | None:
        """None means grading must be done by a human."""

    def embed(self, text: str) -> list[float]: ...
