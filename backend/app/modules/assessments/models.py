import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin


class AssessmentDefinition(IdMixin, TimestampMixin, Base):
    __tablename__ = "assessment_definitions"
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(16))  # quiz | written | mixed
    skill_tags: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    versions: Mapped[list["AssessmentVersion"]] = relationship(
        lazy="selectin", order_by="AssessmentVersion.version", back_populates="definition"
    )

    @property
    def latest(self) -> "AssessmentVersion | None":
        return self.versions[-1] if self.versions else None


class AssessmentVersion(IdMixin, TimestampMixin, Base):
    """A draft is editable; once published a version is immutable (a change is a new version). Only published
    versions can be attached to jobs or projects, so a passed attempt always refers to exactly what was taken.

    questions: [{id, type: mcq|multi_select|short_text|long_text|numeric|url|file, prompt, points, required,
                 options: [{id, text}], correct: [option_id], correct_value, tolerance, allowed_types,
                 rubric: [{criterion, weight, guidance}]}]
    """

    __tablename__ = "assessment_versions"
    __table_args__ = (UniqueConstraint("definition_id", "version"),)
    definition_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessment_definitions.id"))
    version: Mapped[int] = mapped_column(Integer)
    instructions: Mapped[str] = mapped_column(Text, default="")
    questions: Mapped[list] = mapped_column(JSONB)
    passing_score: Mapped[int] = mapped_column(Integer, default=70)  # percent
    max_attempts: Mapped[int] = mapped_column(Integer, default=2)
    validity_days: Mapped[int] = mapped_column(Integer, default=365)
    time_limit_minutes: Mapped[int | None] = mapped_column(Integer)
    # If true and the result is fully deterministic (quiz), pass/fail is decided automatically.
    auto_decide: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(16), default="published")  # draft | published
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    deliverables: Mapped[list] = mapped_column(JSONB, default=list)  # expected deliverables for practical work
    # Candidate-facing rules: permitted tools, confidentiality / ownership / permitted use of work samples, adjustments.
    policy: Mapped[dict] = mapped_column(JSONB, default=dict)
    # How the draft was produced: {source: ai|template, model, prompt_version, inputs}. None = written by hand.
    generation: Mapped[dict | None] = mapped_column(JSONB)
    definition: Mapped[AssessmentDefinition] = relationship(lazy="joined", back_populates="versions")


class AssessmentAttempt(IdMixin, TimestampMixin, Base):
    __tablename__ = "assessment_attempts"
    __table_args__ = (UniqueConstraint("expert_id", "version_id", "attempt_no"),)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessment_versions.id"), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="in_progress")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    draft_saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # server-side draft of answers
    answers: Mapped[dict] = mapped_column(JSONB, default=dict)
    auto_score: Mapped[int | None] = mapped_column(Integer)  # percent, as recommended by grader
    breakdown: Mapped[list] = mapped_column(JSONB, default=list)  # per question / criterion with evidence
    grading_source: Mapped[str | None] = mapped_column(String(32))  # deterministic | ai | fixture | manual
    grading_model: Mapped[str | None] = mapped_column(String(120))
    final_score: Mapped[int | None] = mapped_column(Integer)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[AssessmentVersion] = relationship(lazy="joined")


class AssessmentRequirement(IdMixin, TimestampMixin, Base):
    """One assessment step an application (or a project membership) needs.

    A single passed attempt can satisfy many requirements (carry-over) without copying it."""

    __tablename__ = "assessment_requirements"
    __table_args__ = (
        CheckConstraint("(application_id IS NULL) <> (membership_id IS NULL)", name="ck_requirement_parent"),
        UniqueConstraint("application_id", "version_id"),
        UniqueConstraint("membership_id", "version_id"),
    )
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    membership_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("project_memberships.id", ondelete="CASCADE"), index=True
    )
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessment_versions.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | satisfied | failed
    satisfying_attempt_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assessment_attempts.id"))
    carried_over: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[AssessmentVersion] = relationship(lazy="joined")


class AssessmentFile(IdMixin, TimestampMixin, Base):
    """A reference document for a practical assessment (private storage; downloaded through an authorised endpoint)."""

    __tablename__ = "assessment_files"
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessment_versions.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    storage_key: Mapped[str] = mapped_column(String(400))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class AttemptFile(IdMixin, TimestampMixin, Base):
    """A candidate deliverable uploaded for a file question. Reviewed by a person; never sent to an LLM."""

    __tablename__ = "attempt_files"
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessment_attempts.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[str] = mapped_column(String(40))
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    storage_key: Mapped[str] = mapped_column(String(400))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)


class PilotReview(IdMixin, TimestampMixin, Base):
    """A selected domain expert's feedback on one draft version. The reviewer sees only that version and may not
    take it as a candidate afterwards."""

    __tablename__ = "assessment_pilot_reviews"
    __table_args__ = (UniqueConstraint("version_id", "expert_id"),)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessment_versions.id", ondelete="CASCADE"), index=True)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(16), default="invited")  # invited | submitted
    clarity_rating: Mapped[int | None] = mapped_column(Integer)  # 1-5
    difficulty_rating: Mapped[int | None] = mapped_column(Integer)  # 1-5
    feedback: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[AssessmentVersion] = relationship(lazy="joined")


class AttemptGrant(IdMixin, TimestampMixin, Base):
    """An audited extra attempt on one version for one expert. Earlier attempts are kept as they were."""

    __tablename__ = "assessment_attempt_grants"
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessment_versions.id"), index=True)
    extra: Mapped[int] = mapped_column(Integer, default=1)
    reason: Mapped[str] = mapped_column(Text)
    granted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
