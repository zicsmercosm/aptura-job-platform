import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin


class Acknowledgement(IdMixin, TimestampMixin, Base):
    """A record that a user was shown (and acknowledged) one version of a notice or policy. It is evidence of
    information given, not consent and not a lawful basis for processing."""

    __tablename__ = "acknowledgements"
    __table_args__ = (UniqueConstraint("user_id", "kind", "version", "subject_id", name="uq_acknowledgement"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # privacy_notice | ai_processing | assessment_policy
    version: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # e.g. the assessment version
    text_sha256: Mapped[str] = mapped_column(String(64))
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SupportRequest(IdMixin, TimestampMixin, Base):
    """A route to a person: assessment adjustments, payment questions, anything the assistant can't answer."""

    __tablename__ = "support_requests"
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(32))  # assessment_adjustment | payment | project | technical | other
    message: Mapped[str] = mapped_column(Text)
    context: Mapped[dict] = mapped_column(JSONB, default=dict)  # route, related ids; never documents
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | resolved
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
