"""Asynchronous interviews: fixed questions answered in writing or by recording, evaluated on separate dimensions,
decided by a person. Recordings are reviewed by people only; nothing is inferred from voice."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin


class InterviewTemplate(IdMixin, TimestampMixin, Base):
    __tablename__ = "interview_templates"
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    questions: Mapped[list] = mapped_column(JSONB)  # [{id, prompt, guidance, max_minutes}]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class InterviewSession(IdMixin, TimestampMixin, Base):
    __tablename__ = "interview_sessions"
    template_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_templates.id"))
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    application_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("applications.id"))
    questions: Mapped[list] = mapped_column(JSONB)  # snapshot of the template's questions
    # invited | in_progress | submitted | evaluated | decided
    status: Mapped[str] = mapped_column(String(16), default="invited")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answers: Mapped[dict] = mapped_column(JSONB, default=dict)  # qid -> {text, transcript_source, audio_id}
    evaluation: Mapped[dict | None] = mapped_column(JSONB)  # AI suggestion only, never the decision
    outcome: Mapped[str | None] = mapped_column(String(16))  # passed | failed | follow_up
    decision_scores: Mapped[dict | None] = mapped_column(JSONB)
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class InterviewAudio(IdMixin, TimestampMixin, Base):
    __tablename__ = "interview_audio"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_sessions.id"), index=True)
    question_id: Mapped[str] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    storage_key: Mapped[str] = mapped_column(String(300))
