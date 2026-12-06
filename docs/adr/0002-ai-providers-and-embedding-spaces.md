# ADR 0002: Independent LLM and embedding providers, with isolated embedding spaces

- Status: accepted (Phase 2, December 2026)

## Context

The trial has an OpenRouter budget for live testing; production is expected to run on Amazon Bedrock in the client's
AWS account; offline demos and tests need deterministic output with no network. The CV pipeline uses an LLM (structured
extraction, rubric grading) and an embedding model (semantic similarity in ranking), which have different cost, latency
and data-residency trade-offs.

## Decision

- Two interfaces, configured separately: `LLM_PROVIDER` and `EMBEDDING_PROVIDER`, each `fixture`, `openrouter` or
  `bedrock`. `AI_PROVIDER` remains as the older single switch and fills whichever is unset.
- Model ids are per provider and validated at startup. An OpenRouter id must look like `vendor/model`; a Bedrock id must
  not contain `/`. A Bedrock id is never reused with OpenRouter or the reverse.
- Defaults, verified against OpenRouter's live model lists on 2026-12-06:
  - LLM: `anthropic/claude-haiku-5.5` (lists `structured_outputs`; $0.10 / $0.50 per million input / output tokens)
  - Embeddings: `amazon/titan-embed-text-v2` (1024-d, $0.02 per million tokens), the same model family as Bedrock's
    `amazon.titan-embed-text-v2:0`, so production retrieval behaves like the trial.
- No fallback between providers. A failure raises a typed error (`AIConfigError`, `AITransientError`,
  `AIOutputError`); the worker records it and retries the event with backoff, and the failure stays visible.
  On OpenRouter, `provider.allow_fallbacks` is off by default and `provider.require_parameters` is on, so a request
  only goes to an upstream host that supports structured outputs. `data_collection: deny` excludes hosts that retain prompts.
- Structured output: OpenRouter requests use `response_format: json_schema` with `strict: true` and a schema derived
  from the Pydantic model (objects closed, all properties required, unsupported keywords dropped). The response is
  always re-validated with Pydantic before anything is stored, and evidence quotes are checked against the CV.
- Bounded calls: 60 s read timeout, 10 s connect timeout, 2 retries (timeouts, 408, 429, 5xx; `Retry-After` honoured
  up to 30 s). 401/402/403/404 fail at once.
- Usage: each result carries prompt/completion tokens, the cost OpenRouter reports, latency, attempts and the upstream
  host. Stored on `cv_extractions.usage` and on each graded answer's breakdown (ops-only). A call that was billed but
  rejected (invalid or truncated output) records its usage as an `ai_call_failed` audit event per attempt.
- Embedding spaces: every vector is stored with a space id `provider:model:dimensions` (fixture: `fixture-lexical-v1`).
  Matching only compares vectors from the configured space, and only when they are current (project vector computed
  from the current project text, expert vector from the current profile version and content). Changing the embedding
  provider or model therefore never mixes spaces; run `python -m app.tools.reembed` to fill the new space. Old vectors
  stay in their own space until deleted.
- Credentials: `OPENROUTER_API_KEY` from the environment only (Compose passes it to `api` and `worker`, never `web`).
  It is held as a `SecretStr`, never logged, and configuration errors are raised in a way that does not echo it.

- Guard rails added after review: OpenRouter is refused unless `ENVIRONMENT` is in `OPENROUTER_ALLOWED_ENVIRONMENTS`
  (default `local,trial`); `OPENROUTER_BASE_URL` must be https; provider error text is never logged or stored (only
  status and error code), because it can echo submitted content; bulk re-embed events name their target space and a
  differently configured worker refuses them; embedding requests carry the same routing preferences as chat.
- Not enforced in code: ordinary CV and project events carry no provider target, so when leaving OpenRouter the
  operator must stop intake and every old worker (or revoke the key at OpenRouter) before the API accepts work under
  the new configuration; editing `.env` does not affect running processes (README, "Switching away from OpenRouter"). Tagging every event with a provider would be a broader outbox change.
- `temperature` is not sent by default: no `anthropic/claude-haiku-5.5` endpoint lists it, and with
  `require_parameters` an unsupported parameter leaves no route (HTTP 404). `python -m app.tools.check_openrouter`
  checks a configuration against the model's live endpoint list before a run.

## Consequences

- Trial inference goes through OpenRouter to whichever upstream host serves the model (e.g. Anthropic or Bedrock), which
  is a different data path from production Bedrock in the client account. Synthetic CVs only during the trial.
- The vector column is fixed at 1024 dimensions; a model with another size needs a migration.
- Expert vectors are kept per space, but a project has one vector slot: switching the embedding space and back means
  re-embedding projects again (`app.tools.reembed`). Until then matching leaves similarity out rather than mixing spaces.
