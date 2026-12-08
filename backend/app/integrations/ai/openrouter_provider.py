"""OpenRouter provider for live trial inference (chat completions with strict JSON-schema output, and embeddings).

- The API key comes from OPENROUTER_API_KEY only. It is sent in the Authorization header and never logged,
  stored, returned in errors or exposed to the browser (the web app never sees backend settings).
- Every call has a bounded timeout and a bounded number of retries (timeouts, 408/429/5xx only, honouring
  Retry-After up to 30 s). Anything else fails at once with a typed error.
- `provider.require_parameters` makes OpenRouter route only to upstream hosts that support structured outputs;
  `allow_fallbacks` is off unless configured, and `data_collection: deny` excludes hosts that retain prompts.
- There is no fallback to another provider or model: a failure raises, and the worker retries the event.
- Responses are validated against the Pydantic schema before anything is stored. Usage (tokens, cost reported by
  OpenRouter, latency, upstream host) is returned with each result."""
import json
import re
import logging
import random
import time

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.integrations.ai.base import (AIConfigError, AIOutputError, AIOutputTruncated, AITransientError, ExtractionResult, StructuredResult, GradeResult,
                                      embedding_space)
from app.integrations.ai.prompts import CV_PROMPT_VERSION, CV_SYSTEM, GRADE_SYSTEM, cv_user_message, grade_user_message
from app.integrations.ai.schemas import CvExtractionOutput, GradeOutput
from app.integrations.ai.structured import strict_schema

log = logging.getLogger("ai.openrouter")

RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504, 524, 529}
CONFIG_STATUS = {401: "API key rejected", 402: "insufficient OpenRouter credits", 403: "request refused (moderation or key limits)",
                 404: "model or endpoint not found (check the model id and that it supports structured outputs)"}
MAX_RETRY_AFTER = 30.0


_TOKEN = re.compile(r"[A-Za-z0-9_.-]{1,40}")
FINISH_REASONS = {"stop", "length", "content_filter", "tool_calls", "function_call", "error"}


def _safe_code(value) -> str:
    """Provider-controlled values are only echoed when they look like codes: an int, or a short token of letters,
    digits, '_', '.', '-'. Anything else (which could carry submitted text) is replaced."""
    if isinstance(value, bool):
        return "unrecognised"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and _TOKEN.fullmatch(value):
        return value
    return "unrecognised"


_MODEL_ID = re.compile(r"[A-Za-z0-9_.:/-]{1,100}")


def _safe_finish_reason(value) -> str | None:
    if value is None or (isinstance(value, str) and value in FINISH_REASONS):
        return value
    return "unrecognised"


def _safe_id(value, pattern=_TOKEN) -> str | None:
    """Model, upstream and generation ids are stored and audited, so only identifier-shaped strings are kept."""
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _safe_count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _safe_cost(value) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if value >= 0 and value == value and value != float("inf") else None


def _error_code(resp: httpx.Response) -> str:
    """Allowlisted error metadata only. Provider error messages can echo submitted content (CV text), so they are
    never copied into logs, exceptions or the outbox."""
    try:
        err = resp.json().get("error") or {}
        code = err.get("code") if isinstance(err, dict) else None
        return "no error code" if code is None else f"error code {_safe_code(code)}"
    except Exception:  # noqa: BLE001 - body is not JSON
        return "non-JSON error body"


class OpenRouterClient:
    def __init__(self, transport: httpx.BaseTransport | None = None, sleep=time.sleep) -> None:
        s = get_settings()
        if s.openrouter_api_key is None:
            raise AIConfigError("OPENROUTER_API_KEY is not set")
        self.max_retries = max(0, s.ai_max_retries)
        self._sleep = sleep
        self._http = httpx.Client(
            base_url=s.openrouter_base_url.rstrip("/"),
            timeout=httpx.Timeout(float(s.ai_timeout_seconds), connect=10.0),
            headers={"Authorization": f"Bearer {s.openrouter_api_key.get_secret_value()}", "Content-Type": "application/json"},
            transport=transport,
        )

    def _delay(self, attempt: int, resp: httpx.Response | None) -> float:
        if resp is not None and (ra := resp.headers.get("retry-after")):
            try:
                return min(float(ra), MAX_RETRY_AFTER)
            except ValueError:
                pass
        return min(2.0 ** attempt + random.uniform(0, 0.5), MAX_RETRY_AFTER)

    def post(self, path: str, body: dict) -> tuple[dict, dict]:
        """POST with bounded retries. Returns (json, meta) where meta has latency_ms and attempts."""
        started = time.monotonic()
        last = ""
        for attempt in range(self.max_retries + 1):
            resp = None
            try:
                resp = self._http.post(path, json=body)
            except httpx.TimeoutException:
                last = "timed out"
            except httpx.TransportError as exc:
                last = f"network error ({type(exc).__name__})"
            else:
                if resp.status_code == 200:
                    try:
                        data = resp.json()
                    except ValueError:
                        raise AIOutputError("OpenRouter returned a non-JSON response") from None
                    # Errors after routing can arrive with HTTP 200 and an `error` object.
                    if isinstance(data, dict) and data.get("error"):
                        err = data["error"]
                        code = err.get("code") if isinstance(err, dict) else None
                        if code in RETRYABLE_STATUS:
                            last = f"upstream error {_safe_code(code)}"
                        else:
                            raise AIOutputError(f"OpenRouter returned an error in a 200 response (code {_safe_code(code)})")
                    else:
                        return data, {"latency_ms": round(1000 * (time.monotonic() - started)), "attempts": attempt + 1}
                elif resp.status_code in CONFIG_STATUS:
                    raise AIConfigError(f"OpenRouter {resp.status_code}: {CONFIG_STATUS[resp.status_code]} ({_error_code(resp)})")
                elif resp.status_code in RETRYABLE_STATUS:
                    last = f"HTTP {resp.status_code} ({_error_code(resp)})"
                else:
                    raise AIOutputError(f"OpenRouter HTTP {resp.status_code} ({_error_code(resp)})")
            if attempt < self.max_retries:
                delay = self._delay(attempt, resp)
                log.warning("OpenRouter %s %s; retry %d/%d in %.1fs", path, last, attempt + 1, self.max_retries, delay)
                self._sleep(delay)
        raise AITransientError(f"OpenRouter {path} failed after {self.max_retries + 1} attempt(s): {last}")


def provider_prefs(structured: bool) -> dict:
    """Routing preferences shared by chat and embedding calls: no upstream fallback unless configured, and only
    upstream hosts that don't retain or train on prompts (`data_collection: deny`; not a zero-retention guarantee)."""
    s = get_settings()
    prefs: dict = {"allow_fallbacks": s.openrouter_allow_fallbacks, "data_collection": "deny"}
    if structured:
        prefs = {"require_parameters": True, **prefs}
    if s.openrouter_provider_order:
        prefs["order"] = [p.strip() for p in s.openrouter_provider_order.split(",") if p.strip()]
    return prefs


def _usage(data: dict, meta: dict) -> dict:
    """Every provider-supplied field is type- and shape-checked, so provider free text never reaches stored usage,
    audits or exception messages."""
    u = data.get("usage")
    u = u if isinstance(u, dict) else {}
    return {
        "provider": "openrouter",
        "model": _safe_id(data.get("model"), _MODEL_ID),
        "upstream": _safe_id(data.get("provider")),
        "generation_id": _safe_id(data.get("id"), _MODEL_ID),
        "prompt_tokens": _safe_count(u.get("prompt_tokens")),
        "completion_tokens": _safe_count(u.get("completion_tokens")),
        "total_tokens": _safe_count(u.get("total_tokens")),
        "cost_usd": _safe_cost(u.get("cost")),  # OpenRouter reports cost in credits (USD)
        **meta,
    }


class OpenRouterLLM:
    name = "openrouter"

    def __init__(self, client: OpenRouterClient | None = None) -> None:
        self.s = get_settings()
        self.client = client or OpenRouterClient()

    def _structured(self, model: str, system: str, user: str, name: str, schema_model: type[BaseModel]) -> tuple[BaseModel, dict]:
        body = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": strict_schema(schema_model)}},
            "provider": provider_prefs(structured=True),
            "max_tokens": self.s.ai_max_output_tokens,
        }
        # No `temperature` by default: with require_parameters, every parameter sent must be supported by the
        # upstream endpoint, and no claude-haiku-5.5 endpoint lists temperature (checked 2026-12-06), so sending
        # it leaves no route (HTTP 404). `python -m app.tools.check_openrouter` verifies a configuration.
        if self.s.ai_temperature is not None:
            body["temperature"] = self.s.ai_temperature
        if self.s.openrouter_reasoning_effort:
            body["reasoning"] = {"effort": self.s.openrouter_reasoning_effort}
        data, meta = self.client.post("/chat/completions", body)
        usage = _usage(data, meta)
        choices = data.get("choices") or []
        if not choices:
            raise AIOutputError("OpenRouter returned no choices", usage)
        choice = choices[0]
        if choice.get("finish_reason") == "length":
            raise AIOutputTruncated(f"Output truncated at {self.s.ai_max_output_tokens} tokens", usage)
        content = (choice.get("message") or {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise AIOutputError(f"Empty response (finish_reason={_safe_finish_reason(choice.get('finish_reason'))})", usage)
        try:
            return schema_model.model_validate(json.loads(content)), usage
        except ValueError as exc:
            # Only the error type and count: pydantic messages can quote the model's output, which quotes the CV.
            count = exc.error_count() if isinstance(exc, ValidationError) else 1
            raise AIOutputError(f"Structured output failed validation ({type(exc).__name__}, {count} error(s))", usage) from None

    def structured(self, capability: str, system: str, user: str, tool_name: str, schema: type[BaseModel]) -> StructuredResult:
        model = self.s.resolved_model(capability)
        out, usage = self._structured(model, system, user, tool_name, schema)
        return StructuredResult(output=out, source="ai", model_id=model, usage=usage)

    def extract_cv(self, text: str) -> ExtractionResult | None:
        model = self.s.resolved_cv_parser_model
        out, usage = self._structured(model, CV_SYSTEM, cv_user_message(text), "record_cv", CvExtractionOutput)
        return ExtractionResult(output=out, source="ai", model_id=model, prompt_version=CV_PROMPT_VERSION, usage=usage)

    def grade_answer(self, question: str, rubric: list[dict], answer: str) -> GradeResult | None:
        model = self.s.resolved_grading_model
        out, usage = self._structured(model, GRADE_SYSTEM, grade_user_message(question, rubric, answer), "record_grade", GradeOutput)
        return GradeResult(output=out, source="ai", model_id=model, usage=usage)


class OpenRouterEmbedder:
    name = "openrouter"

    def __init__(self, client: OpenRouterClient | None = None) -> None:
        self.s = get_settings()
        self.model = self.s.resolved_embedding_model
        self.dims = self.s.embedding_dimensions
        self.space_id = embedding_space("openrouter", self.model, self.dims)
        self.client = client or OpenRouterClient()

    def embed(self, text: str) -> list[float]:
        body: dict = {"model": self.model, "input": text[:30_000], "encoding_format": "float",
                      "provider": provider_prefs(structured=False)}
        if self.s.openrouter_embedding_send_dimensions:
            body["dimensions"] = self.dims
        data, _ = self.client.post("/embeddings", body)
        try:
            vec = data["data"][0]["embedding"]
        except (KeyError, IndexError, TypeError):
            raise AIOutputError("Embedding response has no vector") from None
        if not isinstance(vec, list) or len(vec) != self.dims:
            raise AIOutputError(f"Embedding model {self.model} returned {len(vec) if isinstance(vec, list) else '?'} dimensions, "
                                f"expected {self.dims}")
        return [float(v) for v in vec]
