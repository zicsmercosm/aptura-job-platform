"""Application settings, read from environment variables (see .env.example)."""
from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Hosts that can only be the local MinIO from the Compose stack or a developer machine.
LOCAL_S3_HOSTS = frozenset({"minio", "localhost", "127.0.0.1", "::1"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "local"
    database_url: str = "postgresql+psycopg://app:app@localhost:5432/expert_sourcing"
    secret_key: str = "dev-only-change-me"
    session_ttl_hours: int = 24 * 7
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

    # AI: "fixture" (no cloud, labelled) or "bedrock"
    ai_provider: str = "fixture"
    cv_parser_model: str = "eu.anthropic.claude-haiku-5-5"
    grading_model: str = "eu.anthropic.claude-haiku-5-5"
    embedding_model: str = "amazon.titan-embed-text-v2:0"
    embedding_dimensions: int = 1024
    ai_timeout_seconds: int = 60
    ai_max_retries: int = 3

    operational_timezone: str = "Europe/London"
    max_upload_mb: int = 10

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
