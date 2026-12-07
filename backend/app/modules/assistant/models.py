"""Assistant outcome metadata. No question or answer text is stored (ADR 0004): only the mode, the outcome class and
the prompt version, so false refusals and blocked requests can be counted and a recent refusal can be recognised when a
follow-up message tries to continue it."""
import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin


class AssistantEvent(IdMixin, TimestampMixin, Base):
    __tablename__ = "assistant_events"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    audience: Mapped[str] = mapped_column(String(8))  # expert | ops
    mode: Mapped[str] = mapped_column(String(16))  # normal | restricted | ops
    restriction: Mapped[str | None] = mapped_column(String(32))
    outcome: Mapped[str] = mapped_column(String(24))  # answered | refused | handoff | error | validation_failed
    classification: Mapped[str | None] = mapped_column(String(32))
    rule: Mapped[str | None] = mapped_column(String(48))  # the deterministic rule or validator that decided, if any
    prompt_version: Mapped[str | None] = mapped_column(String(48))
    provider: Mapped[str | None] = mapped_column(String(16))
