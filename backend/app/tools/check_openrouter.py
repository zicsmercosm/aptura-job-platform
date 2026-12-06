"""Check, before a live run, that OpenRouter can route the configured requests.

    python -m app.tools.check_openrouter

For the LLM model: lists its upstream endpoints and which of them support every parameter this app sends
(structured outputs plus anything optional that is configured). With `provider.require_parameters`, a request is
only routed to such an endpoint, so "none" here means every call would fail with HTTP 404. For the embedding model:
checks it is listed and, when possible, that it returns the configured number of dimensions (one tiny call).
Exits non-zero if a check fails. Never prints the API key."""
import sys

from app.core.config import get_settings
from app.integrations.ai.openrouter_provider import OpenRouterClient


def required_params() -> set[str]:
    s = get_settings()
    params = {"response_format", "structured_outputs", "max_tokens"}
    if s.ai_temperature is not None:
        params.add("temperature")
    if s.openrouter_reasoning_effort:
        params.add("reasoning")
    return params


def main() -> int:
    s = get_settings()
    client = OpenRouterClient()
    ok = True
    if s.resolved_llm_provider == "openrouter":
        for model in sorted({s.resolved_cv_parser_model, s.resolved_grading_model}):
            resp = client._http.get(f"/models/{model.lstrip('~')}/endpoints")
            if resp.status_code != 200:
                print(f"LLM {model}: not found on OpenRouter (HTTP {resp.status_code})")
                ok = False
                continue
            need = required_params()
            endpoints = resp.json()["data"]["endpoints"]
            usable = [e["provider_name"] for e in endpoints if need <= set(e.get("supported_parameters") or [])]
            print(f"LLM {model}: {len(endpoints)} endpoint(s); usable with {sorted(need)}: {usable or 'none'}")
            if not usable:
                missing = {p for e in endpoints for p in need - set(e.get("supported_parameters") or [])}
                print(f"  every endpoint lacks at least one of: {sorted(missing)}")
                ok = False
    if s.resolved_embedding_provider == "openrouter":
        from app.integrations.ai.openrouter_provider import OpenRouterEmbedder

        try:
            vec = OpenRouterEmbedder(client).embed("connectivity check")
            print(f"Embeddings {s.resolved_embedding_model}: OK, {len(vec)} dimensions")
        except Exception as exc:  # noqa: BLE001
            print(f"Embeddings {s.resolved_embedding_model}: {exc}")
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
