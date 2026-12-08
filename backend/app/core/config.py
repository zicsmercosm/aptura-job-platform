"""Application settings, read from environment variables (see .env.example)."""
from functools import lru_cache
import re
from typing import Literal
from urllib.parse import urlparse

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Hosts that can only be the local MinIO from the Compose stack or a developer machine.
LOCAL_S3_HOSTS = frozenset({"minio", "localhost", "127.0.0.1", "::1"})

class ConfigError(RuntimeError):
    """Invalid configuration. Its message never includes setting values that may be secrets."""


AIProviderName = Literal["fixture", "openrouter", "bedrock"]
# Vector column width (see app.modules.experts.models.EMBEDDING_DIM). Changing it needs a migration.
VECTOR_DIM = 1024

DEFAULT_MODELS: dict[str, dict[str, str]] = {
    # Verified against OpenRouter's /api/v1/models and /api/v1/embeddings/models on 2026-12-06:
    # claude-haiku-5.5 lists structured_outputs; titan-embed-text-v2 returns 1024-d vectors.
    "openrouter": {"llm": "anthropic/claude-haiku-5.5", "embedding": "amazon/titan-embed-text-v2"},
    "bedrock": {"llm": "eu.anthropic.claude-haiku-5-5", "embedding": "amazon.titan-embed-text-v2:0"},
    "fixture": {"llm": "fixture", "embedding": "fixture-lexical-v1"},
}
# LLM capability -> the setting holding its model id. Each capability is configured (and costed) separately.
LLM_CAPABILITIES: dict[str, str] = {
    "cv_parser": "cv_parser_model",
    "grading": "grading_model",
    "assessment_generation": "assessment_generation_model",
    "assistant": "assistant_model",
    "interview_evaluation": "interview_evaluation_model",
    "integrity_followups": "integrity_followups_model",
    "compliance_assistant": "compliance_assistant_model",
    "assistant_restricted": "assistant_restricted_model",
    "assistant_guard": "assistant_guard_model",
    "interview_followup": "interview_followup_model",
    "job_description_draft": "job_description_draft_model",
    "interview_draft": "interview_draft_model",
    "live_interview": "live_interview_model",
}
_OPENROUTER_ID = re.compile(r"^~?[a-z0-9][a-z0-9._-]*/[A-Za-z0-9._:~-]+$")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "local"
    database_url: str = "postgresql+psycopg://app:app@localhost:5432/expert_sourcing"
    secret_key: str = "dev-only-change-me"
    session_ttl_hours: int = 24 * 7
    # Workforce calendar: weeks run Saturday 00:00 to Saturday 00:00 in this IANA timezone; instants are stored in UTC.
    operational_timezone: str = "Europe/London"
    profile_refresh_days: int = 90
    profile_refresh_reminder_days: int = 7
    profile_stale_after_days: int = 30
    staffing_offer_hours: int = 48
    # Illustrative weekly target shown (clearly labelled) when an expert's capacity is unknown. Never used in totals.
    staffing_illustrative_weekly_hours: int = 40
    cookie_secure: bool = False

    # Storage: "s3" (MinIO locally, S3 in AWS) or "local" (filesystem, tests only)
    storage_backend: Literal["s3", "local"] = "s3"
    s3_bucket: str = "expert-sourcing"
    s3_endpoint_url: str | None = None
    # Only for S3-compatible local stores (MinIO). In AWS, leave unset and use the task role.
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    # Explicit SSE on every upload. Set to an empty value only for stores without KMS (local MinIO).
    s3_server_side_encryption: str | None = "AES256"
    local_storage_dir: str = "/tmp/expert-sourcing-files"

    # Queue: "db" (worker claims outbox rows directly) or "sqs" (outbox -> SQS/ElasticMQ -> worker)
    queue_backend: Literal["db", "sqs"] = "db"
    sqs_queue_url: str | None = None
    sqs_endpoint_url: str | None = None
    sqs_dlq_url: str | None = None  # drained by the demo reset; in AWS, alarm on it instead
    # Only for a local SQS emulator (ElasticMQ). In AWS, leave unset and use the task role.
    sqs_access_key_id: str | None = None
    sqs_secret_access_key: str | None = None

    aws_region: str = "eu-west-2"

    # --- AI -------------------------------------------------------------------------------------------
    # The LLM (CV extraction, written-answer grading) and the embedding model are configured separately, so they
    # can come from different providers. Each is one of:
    #   fixture    : no network, deterministic, every output labelled (offline demos and tests)
    #   openrouter : live trial inference with the OpenRouter key from the environment
    #   bedrock    : AWS production inference through the default credential chain (task role in ECS)
    # AI_PROVIDER is the older single switch; it is used for either side that is not set explicitly.
    ai_provider: AIProviderName = "fixture"
    llm_provider: AIProviderName | None = None
    embedding_provider: AIProviderName | None = None
    # Model ids are provider-specific (OpenRouter "vendor/model", Bedrock "eu.anthropic..."); empty = provider default.
    cv_parser_model: str | None = None
    grading_model: str | None = None
    # Per-capability model ids (empty = the provider default, Claude Haiku 5.5). Raise one to a stronger model only
    # where an eval shows a meaningful improvement for that capability.
    assessment_generation_model: str | None = None
    assistant_model: str | None = None
    interview_evaluation_model: str | None = None
    integrity_followups_model: str | None = None
    compliance_assistant_model: str | None = None
    assistant_restricted_model: str | None = None
    assistant_guard_model: str | None = None
    interview_followup_model: str | None = None
    job_description_draft_model: str | None = None
    interview_draft_model: str | None = None
    # The conversational interviewer in live audio/video interviews (one short completion per spoken turn).
    live_interview_model: str | None = None
    embedding_model: str | None = None
    embedding_dimensions: int = 1024
    ai_timeout_seconds: int = 60          # per HTTP call (read timeout); connect timeout is 10 s
    ai_max_retries: int = 2               # retries after the first try, for timeouts, 429 and 5xx only
    ai_max_output_tokens: int = 4096
    # Unset = model default. Newer models/endpoints may not accept it (OpenRouter then finds no route).
    ai_temperature: float | None = None

    # OpenRouter (only read when a provider above is "openrouter"). Never logged or sent to the browser.
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    # Off by default: a request goes to the model's first eligible upstream host or fails visibly.
    openrouter_allow_fallbacks: bool = False
    # Optional upstream order, comma-separated OpenRouter provider slugs (e.g. "anthropic,amazon-bedrock").
    openrouter_provider_order: str | None = None
    # Only send `dimensions` for embedding models that accept it (e.g. openai/text-embedding-3-*).
    openrouter_embedding_send_dimensions: bool = False
    # OpenRouter sends CV and profile text to a third party: only these environments may enable it. Keep the
    # trial deployment and its (synthetic) data separate from any deployment that holds real expert data.
    openrouter_allowed_environments: str = "local,trial"
    # Optional reasoning effort for models that reason by default (e.g. "low"); unset = model default.
    openrouter_reasoning_effort: str | None = None

    # --- Live audio/video interviews (experimental) ------------------------------------------------------
    # Off by default everywhere. When on, it still needs DAILY_API_KEY, DEEPGRAM_API_KEY and an OpenRouter LLM;
    # missing pieces make the live format unavailable (reported by /api/interviews/live/availability), never a
    # startup failure. Keys stay server-side: the browser only ever receives a short-lived, room-scoped Daily token.
    live_interview_enabled: bool = False
    # daily: real calls (needs the keys below and the live-agent process). fixture: no media and no providers; a scripted,
    # clearly labelled conversation for automated tests, hosted verification and offline demos.
    live_interview_transport: Literal["daily", "fixture"] = "daily"
    daily_api_key: SecretStr | None = None
    daily_api_url: str = "https://api.daily.co/v1"
    deepgram_api_key: SecretStr | None = None
    live_interview_stt_model: str = "nova-3-general"
    live_interview_stt_language: str = "en"
    live_interview_tts_voice: str | None = None  # Deepgram Aura voice; empty = "aura-2-helena-en"
    # Opt out of Deepgram's Model Improvement Program (audio not used for training; Deepgram bills opt-out higher).
    deepgram_mip_opt_out: bool = True
    # Bounds: concurrent calls per agent process, longest allowed session, and how long a room may wait for the
    # candidate to join before it is closed as abandoned.
    live_interview_max_concurrent: int = 2
    live_interview_max_minutes: int = 45
    live_interview_join_grace_seconds: int = 300
    live_interview_max_output_tokens: int = 300

    max_upload_mb: int = 10
    # External AI-content detection is off by default. "fixture" gives labelled, simulated results for demos and
    # tests; a real provider (e.g. Pangram) is a documented extension point only, never enabled without a validated
    # contract and a shadow-mode evaluation (docs/COMPLIANCE.md).
    ai_content_detector: Literal["disabled", "fixture"] = "disabled"

    @field_validator("llm_provider", "embedding_provider", "cv_parser_model", "grading_model", "embedding_model",
                     "assessment_generation_model", "assistant_model", "interview_evaluation_model",
                     "integrity_followups_model", "compliance_assistant_model", "assistant_restricted_model",
                     "assistant_guard_model", "interview_followup_model", "job_description_draft_model", "interview_draft_model",
                     "live_interview_model", "daily_api_key", "deepgram_api_key", "live_interview_tts_voice",
                     "openrouter_api_key", "openrouter_provider_order", "openrouter_reasoning_effort", "ai_temperature",
                     mode="before")
    @classmethod
    def _blank_is_unset(cls, v):
        # Compose passes unset variables as empty strings; treat them as "use the default".
        return None if isinstance(v, str) and not v.strip() else v

    # Resolved AI settings ---------------------------------------------------------------------------
    @property
    def resolved_llm_provider(self) -> str:
        return self.llm_provider or self.ai_provider

    @property
    def resolved_embedding_provider(self) -> str:
        return self.embedding_provider or self.ai_provider

    @property
    def resolved_cv_parser_model(self) -> str:
        return self.cv_parser_model or DEFAULT_MODELS[self.resolved_llm_provider]["llm"]

    @property
    def resolved_grading_model(self) -> str:
        return self.grading_model or DEFAULT_MODELS[self.resolved_llm_provider]["llm"]

    def resolved_model(self, capability: str) -> str:
        """Model id for one LLM capability (see LLM_CAPABILITIES)."""
        explicit = getattr(self, LLM_CAPABILITIES[capability])
        return explicit or DEFAULT_MODELS[self.resolved_llm_provider]["llm"]

    @property
    def resolved_embedding_model(self) -> str:
        return self.embedding_model or DEFAULT_MODELS[self.resolved_embedding_provider]["embedding"]

    @field_validator("operational_timezone")
    @classmethod
    def _valid_timezone(cls, v: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ConfigError("OPERATIONAL_TIMEZONE must be an IANA timezone name such as Europe/London") from None
        return v

    @model_validator(mode="after")
    def _ai_settings_consistent(self) -> "Settings":
        # Fail at startup, not on the first CV: a Bedrock id sent to OpenRouter (or the reverse) can only error.
        problems = []
        llm, emb = self.resolved_llm_provider, self.resolved_embedding_provider
        live_used = self.live_interview_enabled and self.live_interview_transport == "daily"
        # The live interview model is only used by the live agent: an unused override never blocks the API's startup.
        checks = [(field.upper(), llm, self.resolved_model(cap), getattr(self, field)) for cap, field in LLM_CAPABILITIES.items()
                  if cap != "live_interview" or live_used]
        checks.append(("EMBEDDING_MODEL", emb, self.resolved_embedding_model, self.embedding_model))
        for label, provider, model, explicit in checks:
            if provider == "openrouter" and not _OPENROUTER_ID.match(model):
                problems.append(f"{label}={model!r} is not an OpenRouter model id (expected 'vendor/model', "
                                "e.g. 'anthropic/claude-haiku-5.5'); Bedrock ids do not work with OpenRouter")
            elif provider == "bedrock" and "/" in model and not model.startswith("arn:"):
                problems.append(f"{label}={model!r} looks like an OpenRouter id; Bedrock needs a Bedrock model or "
                                "inference-profile id, e.g. 'eu.anthropic.claude-haiku-5-5'")
            elif provider == "fixture" and explicit:
                problems.append(f"{label} is set but its provider is 'fixture', which ignores model ids")
        if "openrouter" in (llm, emb):
            allowed = {e.strip() for e in self.openrouter_allowed_environments.split(",") if e.strip()}
            if self.environment not in allowed:
                problems.append(f"OpenRouter is a trial-only provider and is not allowed with ENVIRONMENT={self.environment!r} "
                                f"(allowed: {sorted(allowed)}); use Bedrock, or isolate the trial deployment and add it to "
                                "OPENROUTER_ALLOWED_ENVIRONMENTS")
            url = urlparse(self.openrouter_base_url)
            if not (url.scheme == "https" or (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1"))):
                problems.append("OPENROUTER_BASE_URL must use https:// (plain http only for a loopback test server): "
                                "the API key is sent with every request")
        if "openrouter" in (llm, emb) and self.openrouter_api_key is None:
            problems.append("OPENROUTER_API_KEY is required when LLM_PROVIDER or EMBEDDING_PROVIDER is 'openrouter'")
        if self.embedding_dimensions != VECTOR_DIM:
            problems.append(f"EMBEDDING_DIMENSIONS must be {VECTOR_DIM}: the vector columns are {VECTOR_DIM}-d "
                            "(a different size needs a migration)")
        if problems:
            # Not a ValueError: pydantic would wrap that in a ValidationError that echoes every input value,
            # including OPENROUTER_API_KEY, into the startup log.
            raise ConfigError("Invalid AI configuration: " + "; ".join(problems))
        return self

    @model_validator(mode="after")
    def _encryption_only_off_locally(self) -> "Settings":
        # Turning off explicit SSE is a local-MinIO convenience; refuse it anywhere else so a copied demo
        # setting can't silently send CVs and identity documents to a real bucket unencrypted.
        if self.storage_backend == "s3" and not self.s3_server_side_encryption:
            host = urlparse(self.s3_endpoint_url or "").hostname
            if self.environment != "local" or host not in LOCAL_S3_HOSTS:
                raise ValueError("S3_SERVER_SIDE_ENCRYPTION may only be empty with ENVIRONMENT=local and a local MinIO "
                                 f"S3_ENDPOINT_URL (host one of {sorted(LOCAL_S3_HOSTS)}).")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
