"""Provider-neutral AI interfaces.

The LLM (structured CV extraction, rubric grading) and the embedder are separate interfaces with separate
configuration, so each can come from a different provider. Implementations never fall back to another provider:
a failure raises one of the errors below and the caller (the worker) records it and retries."""
from dataclasses import dataclass, field
from typing import Protocol

from app.integrations.ai.schemas import CvExtractionOutput, GradeOutput


class AIError(RuntimeError):
    """Base class. Messages never contain credentials or provider-supplied free text.

    `usage` carries tokens/cost when the provider billed the call even though the result was rejected
    (e.g. truncated or invalid output); it is appended to the message so the outbox's last_error keeps it."""

    def __init__(self, message: str, usage: dict | None = None):
        self.usage = usage or {}
        if self.usage:
            keep = {k: self.usage.get(k) for k in ("model", "prompt_tokens", "completion_tokens", "cost_usd", "latency_ms")}
            message = f"{message} [usage: {', '.join(f'{k}={v}' for k, v in keep.items() if v is not None)}]"
        super().__init__(message)


class AIConfigError(AIError):
    """Misconfiguration or rejected credentials (401/402/403/404). Retrying won't help."""


class AITransientError(AIError):
    """Timeout, rate limit or upstream 5xx that survived the provider's own bounded retries."""


class AIOutputError(AIError):
    """The model answered, but not with output that passes the schema (invalid JSON, wrong shape, truncated)."""


class AIOutputTruncated(AIOutputError):
    """The answer stopped at the output token limit. A smaller request may succeed; other output errors give no such hint."""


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


@dataclass
class StructuredResult:
    """One validated structured-output call for a named capability (assessment generation, assistant, ...)."""
    output: object
    source: str  # ai
    model_id: str
    usage: dict = field(default_factory=dict)


class LLMProvider(Protocol):
    name: str

    def structured(self, capability: str, system: str, user: str, tool_name: str, schema: type) -> StructuredResult | None:
        """Generic structured call. None means the provider has no model (fixture mode): callers use their own
        labelled deterministic path, never a fabricated 'AI' result."""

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
