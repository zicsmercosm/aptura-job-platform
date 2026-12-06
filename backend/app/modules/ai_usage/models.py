import uuid

from sqlalchemy import Integer, Numeric, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin


class AiCall(IdMixin, TimestampMixin, Base):
    """One billed (or attempted) LLM call: which capability, model and prompt version, what it cost, how long it took.
    Holds metadata only, never prompt or output text."""

    __tablename__ = "ai_calls"
    capability: Mapped[str] = mapped_column(String(48), index=True)
    provider: Mapped[str] = mapped_column(String(24))
    model: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))  # ok | error
    error_kind: Mapped[str | None] = mapped_column(String(48))
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    subject_type: Mapped[str | None] = mapped_column(String(48))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
