"""Run one structured LLM capability and record its usage (model, prompt version, tokens, cost, latency).

Failures are recorded in their own transaction, so a rejected (but billed) call stays visible even though the
request that made it rolls back. The provider is never swapped on failure: an error is shown, not hidden."""
import time
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.errors import DomainError
from app.integrations.ai import get_llm
from app.integrations.ai.base import AIConfigError, AIError, StructuredResult
from app.modules.ai_usage.models import AiCall


def _row(capability: str, prompt_version: str, status: str, usage: dict, subject_type, subject_id, error_kind=None) -> AiCall:
    return AiCall(
        capability=capability, provider=get_settings().resolved_llm_provider, model=usage.get("model"),
        prompt_version=prompt_version, status=status, error_kind=error_kind,
        prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
        cost_usd=usage.get("cost_usd"), latency_ms=usage.get("latency_ms"), subject_type=subject_type, subject_id=subject_id,
    )


def unavailable(exc: AIError) -> DomainError:
    """The 502 the UI shows for a provider failure (for callers that catch the AIError themselves)."""
    hint = "check the AI configuration" if isinstance(exc, AIConfigError) else "try again in a moment"
    return DomainError("ai_unavailable", f"The AI provider could not complete this request ({type(exc).__name__}); {hint}. "
                       "Nothing was changed.", 502)


def run(db: Session, capability: str, prompt_version: str, system: str, user: str, tool_name: str, schema: type, *,
        subject_type: str | None = None, subject_id: uuid.UUID | None = None, raise_domain: bool = True) -> StructuredResult | None:
    """Returns None in fixture mode (no model configured). With raise_domain the caller gets a 502 DomainError the
    UI can show; otherwise the AIError propagates (the worker retries it)."""
    llm = get_llm()
    started = time.monotonic()
    try:
        res = llm.structured(capability, system, user, tool_name, schema)
    except AIError as exc:
        usage = {"latency_ms": round(1000 * (time.monotonic() - started)), **(exc.usage or {})}
        with SessionLocal() as other:
            other.add(_row(capability, prompt_version, "error", usage, subject_type, subject_id, type(exc).__name__))
            other.commit()
        if not raise_domain:
            raise
        raise unavailable(exc) from None
    if res is None:
        return None
    # Billed usage is kept even if the caller later rejects the output and rolls back its own transaction.
    with SessionLocal() as other:
        other.add(_row(capability, prompt_version, "ok", {"model": res.model_id, **res.usage}, subject_type, subject_id))
        other.commit()
    return res


def record(db: Session, capability: str, prompt_version: str, model: str | None, usage: dict | None, *,
           subject_type: str | None = None, subject_id: uuid.UUID | None = None) -> None:
    """Log a successful call made through a provider's dedicated method (CV extraction, written-answer grading), so
    every capability shows up in ai_calls with the same fields. Committed in its own session, like run(), so a billed call
    stays logged even if the caller's transaction later rolls back (e.g. a later answer in the same grading job fails)."""
    with SessionLocal() as other:
        other.add(_row(capability, prompt_version, "ok", {"model": model, **(usage or {})}, subject_type, subject_id))
        other.commit()


def summary(db: Session) -> list[dict]:
    rows = db.execute(
        select(AiCall.capability, AiCall.model, AiCall.prompt_version, AiCall.status, func.count(),
               func.sum(AiCall.prompt_tokens), func.sum(AiCall.completion_tokens), func.sum(AiCall.cost_usd),
               func.avg(AiCall.latency_ms))
        .group_by(AiCall.capability, AiCall.model, AiCall.prompt_version, AiCall.status)
        .order_by(AiCall.capability)
    ).all()
    return [{"capability": c, "model": m, "prompt_version": pv, "status": st, "calls": n, "prompt_tokens": pt,
             "completion_tokens": ct, "cost_usd": float(cost) if cost is not None else None,
             "avg_latency_ms": round(lat) if lat is not None else None} for c, m, pv, st, n, pt, ct, cost, lat in rows]
