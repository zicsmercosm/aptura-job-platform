"""Provider-neutral AI interfaces.

The LLM (structured CV extraction, rubric grading) and the embedder are separate interfaces with separate
configuration, so each can come from a different provider. Implementations never fall back to another provider:
a failure raises one of the errors below and the caller (the worker) records it and retries."""
from dataclasses import dataclass, field
from typing import Protocol

from app.integrations.ai.schemas import CvExtractionOutput, GradeOutput


class AIError(RuntimeError):
    """Base class. Messages never contain credentials."""


class AIConfigError(AIError):
    """Misconfiguration or rejected credentials (401/402/403/404). Retrying won't help."""


class AITransientError(AIError):
    """Timeout, rate limit or upstream 5xx that survived the provider's own bounded retries."""


class AIOutputError(AIError):
    """The model answered, but not with output that passes the schema (invalid JSON, wrong shape, truncated)."""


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


class LLMProvider(Protocol):
    name: str

    def extract_cv(self, text: str) -> ExtractionResult | None:
        """None means 'no trustworthy extraction available' (e.g. unknown CV in fixture mode)."""

    def grade_answer(self, question: str, rubric: list[dict], answer: str) -> GradeResult | None:
        """None means grading must be done by a human."""


class EmbeddingProvider(Protocol):
    name: str
    # Identifies one similarity space (provider, model and dimensions). Vectors are only ever compared with
    # vectors from the same space; a new space means re-embedding, never mixing.
    space_id: str

    def embed(self, text: str) -> list[float]: ...


def embedding_space(provider: str, model: str, dimensions: int) -> str:
    return f"{provider}:{model}:{dimensions}"
