"""Asynchronous interviews: fixed questions answered in writing or by recording, evaluated on separate dimensions,
decided by a person. Recordings are reviewed by people only; nothing is inferred from voice."""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin


class InterviewTemplate(IdMixin, TimestampMixin, Base):
    """Legacy (PR #3) template. Each one was migrated to an InterviewDefinition with a published version 1; new
    interviews are authored in the library (definitions and versions) below."""
    __tablename__ = "interview_templates"
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    questions: Mapped[list] = mapped_column(JSONB)  # [{id, prompt, guidance, max_minutes}]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class InterviewDefinition(IdMixin, TimestampMixin, Base):
    """A reusable interview qualification. Its versions follow the assessment rules: a draft is editable, a published
    version is immutable, and a change to a published version is a new draft version."""
    __tablename__ = "interview_definitions"
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    domain: Mapped[str | None] = mapped_column(String(100))
    competencies: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    visibility: Mapped[str] = mapped_column(String(16), default="invitation")  # catalogue | invitation
    legacy_template_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interview_templates.id"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    versions: Mapped[list["InterviewVersion"]] = relationship(
        lazy="selectin", order_by="InterviewVersion.version", back_populates="definition")

    @property
    def latest_published(self) -> "InterviewVersion | None":
        pub = [v for v in self.versions if v.status == "published"]
        return pub[-1] if pub else None


class InterviewVersion(IdMixin, TimestampMixin, Base):
    """questions: [{id, prompt, type: open|scenario|technical|behavioural, required, competency, max_minutes,
    reviewer_guidance}]. reviewer_guidance, rubric and reviewer notes are never shown to candidates or to the
    expert support assistant."""
    __tablename__ = "interview_versions"
    __table_args__ = (UniqueConstraint("definition_id", "version", name="uq_interview_version"),)
    definition_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_definitions.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | published | retired
    instructions: Mapped[str] = mapped_column(Text, default="")  # candidate-facing
    questions: Mapped[list] = mapped_column(JSONB, default=list)
    competencies: Mapped[list] = mapped_column(JSONB, default=list)  # the definition's list, pinned at publication
    example_questions: Mapped[list] = mapped_column(JSONB, default=list)  # for adaptive follow-ups; never shown
    rubric: Mapped[list] = mapped_column(JSONB, default=list)  # [{criterion, competency, description, weight}]
    reviewer_guidance: Mapped[str] = mapped_column(Text, default="")
    answer_formats: Mapped[list[str]] = mapped_column(ARRAY(String), default=lambda: ["text", "audio"])
    max_attempts: Mapped[int] = mapped_column(Integer, default=2)
    validity_days: Mapped[int] = mapped_column(Integer, default=365)
    duration_minutes: Mapped[int | None] = mapped_column(Integer)  # set: a timed interview with a server deadline
    invitation_expiry_days: Mapped[int] = mapped_column(Integer, default=7)
    adaptive: Mapped[bool] = mapped_column(Boolean, default=False)
    max_followups: Mapped[int] = mapped_column(Integer, default=0)
    # async: written/recorded answers (PR 5). live: a real-time AI voice/video conversation (experimental), with the
    # written timed format as the accessible alternative. Same qualification, attempts and human decision either way.
    format: Mapped[str] = mapped_column(String(16), default="async")
    max_questions: Mapped[int | None] = mapped_column(Integer)  # live: main questions asked (None = all)
    interviewer_instructions: Mapped[str] = mapped_column(Text, default="")  # live: tone/focus for the AI interviewer
    change_note: Mapped[str] = mapped_column(Text, default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    definition: Mapped[InterviewDefinition] = relationship(lazy="joined", back_populates="versions")


class InterviewRequirement(IdMixin, TimestampMixin, Base):
    """A required interview version, snapshotted onto an application or project membership when it is created, so
    later changes to the job or project do not change it (only an audited ops transition adds one)."""
    __tablename__ = "interview_requirements"
    application_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    membership_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("project_memberships.id", ondelete="CASCADE"), index=True)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_versions.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | satisfied | withdrawn (kept for the record)
    satisfying_session_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interview_sessions.id"))
    carried_over: Mapped[bool] = mapped_column(Boolean, default=False)
    added_by_transition: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[InterviewVersion] = relationship(lazy="joined")


class JobInterview(IdMixin, Base):
    __tablename__ = "job_interviews"
    __table_args__ = (UniqueConstraint("job_id", "interview_version_id"),)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    interview_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_versions.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)


class ProjectInterview(IdMixin, Base):
    __tablename__ = "project_interviews"
    __table_args__ = (UniqueConstraint("project_id", "interview_version_id"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    interview_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_versions.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)


class InterviewSession(IdMixin, TimestampMixin, Base):
    __tablename__ = "interview_sessions"
    template_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interview_templates.id"))
    version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interview_versions.id"), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    source: Mapped[str] = mapped_column(String(16), default="invitation")  # invitation | catalogue | requirement
    membership_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("project_memberships.id"))
    instructions: Mapped[str] = mapped_column(Text, default="")  # snapshot
    rubric: Mapped[list | None] = mapped_column(JSONB)  # snapshot of the version's rubric (reviewers only)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # timed: started + duration (+ adjustments)
    timing: Mapped[dict] = mapped_column(JSONB, default=dict)  # {duration_minutes, adjustments, finalised_by, unanswered}
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # a human-approved pass's validity
    voided_reason: Mapped[str | None] = mapped_column(Text)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    application_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("applications.id"))
    questions: Mapped[list] = mapped_column(JSONB)  # snapshot of the template's questions
    # invited | in_progress | submitted | evaluated | decided | voided (technical failure: not counted as an attempt)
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
    mode: Mapped[str | None] = mapped_column(String(16))  # live | written, fixed when a live-format session starts


class LiveInterviewRoom(IdMixin, TimestampMixin, Base):
    """One private Daily room per live interview session (unique), and the lease of the agent process running it.
    The server deadline stays on the session; the room's expiry follows it."""
    __tablename__ = "live_interview_rooms"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_sessions.id"), unique=True)
    room_name: Mapped[str] = mapped_column(String(128), unique=True)
    room_url: Mapped[str] = mapped_column(String(300))
    transport: Mapped[str] = mapped_column(String(16), default="daily")  # daily | fixture
    candidate_user_id: Mapped[str] = mapped_column(String(36))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # requested -> claimed -> active -> ended
    status: Mapped[str] = mapped_column(String(16), default="requested", index=True)
    agent_id: Mapped[str | None] = mapped_column(String(80))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_requested: Mapped[str | None] = mapped_column(String(32))
    end_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # False while the provider room still has to be deleted (a failed delete is retried by the sweeper).
    provider_closed: Mapped[bool] = mapped_column(Boolean, default=False)
    joins: Mapped[int] = mapped_column(Integer, default=0)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_reason: Mapped[str | None] = mapped_column(String(32))
    telemetry: Mapped[dict] = mapped_column(JSONB, default=dict)  # providers, model, latency, tokens, errors
    events: Mapped[list] = mapped_column(JSONB, default=list)  # bounded list of {kind, at, ...}


class LiveAgentHeartbeat(Base):
    """Each live agent process reports here every few seconds, only while its own configuration (Daily, Deepgram,
    OpenRouter) is complete. The API offers the live format only when an agent with a free slot was seen recently."""
    __tablename__ = "live_agent_heartbeats"
    agent_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    capacity: Mapped[int] = mapped_column(Integer)
    running: Mapped[int] = mapped_column(Integer, default=0)


class InterviewTranscriptSegment(IdMixin, Base):
    """A finished piece of a live interview, saved as soon as it exists. `seq` is stable: a growing answer (the candidate
    paused and went on) updates its row."""
    __tablename__ = "interview_transcript_segments"
    __table_args__ = (UniqueConstraint("session_id", "seq", name="uq_transcript_seq"),)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    speaker: Mapped[str] = mapped_column(String(16))  # interviewer | candidate
    kind: Mapped[str] = mapped_column(String(16))  # intro | question | followup | clarify | answer | remark | warning | close | timeout | resume
    question_id: Mapped[str | None] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stt_confidence: Mapped[float | None] = mapped_column(Float)
    uncertain: Mapped[bool] = mapped_column(Boolean, default=False)
    interrupted: Mapped[bool] = mapped_column(Boolean, default=False)


class InterviewAudio(IdMixin, TimestampMixin, Base):
    __tablename__ = "interview_audio"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_sessions.id"), index=True)
    question_id: Mapped[str] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    storage_key: Mapped[str] = mapped_column(String(300))
