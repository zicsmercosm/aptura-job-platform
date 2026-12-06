import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin


class SubmissionSignal(IdMixin, TimestampMixin, Base):
    """A review signal about one submission (an assessment attempt or a proposal). A signal is a prompt for a person to
    look, never a verdict: it changes no score, status or ranking. Only a person can record a confirmed violation, with
    a reason, after the expert has been shown the finding and had the chance to respond.

    kind: duplicate_file | similar_answer | profile_inconsistency | ai_content_detector | reviewer_note | follow_up
    status: open -> shared (shown to the expert) -> responded -> dismissed | confirmed_violation
    """

    __tablename__ = "submission_signals"
    subject_type: Mapped[str] = mapped_column(String(16))  # attempt | proposal
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(32))  # rule | ops | detector_fixture | detector_<provider> | ai_suggested
    summary: Mapped[str] = mapped_column(Text)  # what an expert would be shown; never another expert's identity
    details: Mapped[dict] = mapped_column(JSONB, default=dict)  # ops-only evidence (ids, scores, provenance)
    status: Mapped[str] = mapped_column(String(24), default="open")
    visible_to_expert: Mapped[bool] = mapped_column(Boolean, default=False)
    shared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expert_response: Mapped[str | None] = mapped_column(Text)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
