import uuid
from datetime import date, datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin
from app.modules.experts.models import EMBEDDING_DIM


class Client(IdMixin, TimestampMixin, Base):
    __tablename__ = "clients"
    name: Mapped[str] = mapped_column(String(160), unique=True)


class Project(IdMixin, TimestampMixin, Base):
    __tablename__ = "projects"
    client_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clients.id"))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="open")  # draft | open | closed
    capacity: Mapped[int] = mapped_column(Integer, default=5)
    mandatory_skills: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    preferred_skills: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    domains: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    min_years_experience: Mapped[int | None] = mapped_column(Integer)
    default_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    weekly_hours: Mapped[int | None] = mapped_column(Integer)
    # How pay is calculated by default: per hour, or per accepted task (default_rate is then per task).
    pay_basis: Mapped[str] = mapped_column(String(8), default="hour", server_default="hour")
    # Task-based projects: the range ops set for one task's length, to turn capacity (minutes) into expected tasks.
    min_minutes_per_task: Mapped[int | None] = mapped_column(Integer)
    max_minutes_per_task: Mapped[int | None] = mapped_column(Integer)

    @property
    def task_minutes(self) -> tuple[int, int] | None:
        """(min, max) minutes per task on a task-based project, else None."""
        if self.pay_basis == "task" and self.min_minutes_per_task and self.max_minutes_per_task:
            return self.min_minutes_per_task, self.max_minutes_per_task
        return None
    payment_frequency: Mapped[str] = mapped_column(String(16), default="weekly")  # weekly | monthly | on_acceptance
    monthly_cutoff_day: Mapped[int] = mapped_column(Integer, default=25)  # used when monthly
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    embedding_model: Mapped[str | None] = mapped_column(String(120))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    # sha256 of project_text() when the embedding was computed; a mismatch means the vector is stale.
    embedding_content_hash: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))

    client: Mapped[Client | None] = relationship(lazy="joined")
    assessments: Mapped[list["ProjectAssessment"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="ProjectAssessment.position"
    )
    interviews: Mapped[list["ProjectInterview"]] = relationship(
        "ProjectInterview", lazy="selectin", cascade="all, delete-orphan", order_by="ProjectInterview.position")


class ProjectAssessment(IdMixin, Base):
    """A project-level test, reusing the same assessment engine."""

    __tablename__ = "project_assessments"
    __table_args__ = (UniqueConstraint("project_id", "assessment_version_id"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    assessment_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessment_versions.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)


class ProjectMembership(IdMixin, TimestampMixin, Base):
    __tablename__ = "project_memberships"
    __table_args__ = (
        # At most one live membership per expert per project; history rows (removed/declined/...) are kept.
        Index(
            "uq_active_membership",
            "project_id",
            "expert_id",
            unique=True,
            postgresql_where=text("status IN ('invited','requirements_pending','ready','assigned')"),
        ),
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), default="invited")
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    invited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_reason: Mapped[str | None] = mapped_column(Text)
    ops_rating: Mapped[int | None] = mapped_column(Integer)  # 1-5 on completion, optional
    match_snapshot: Mapped[dict | None] = mapped_column(JSONB)
    # Set only when an authorised user assigned despite eligibility blockers: {codes, reason, by, at}.
    eligibility_override: Mapped[dict | None] = mapped_column(JSONB)

    project: Mapped[Project] = relationship(lazy="joined")
    terms: Mapped[list["EngagementTerms"]] = relationship(
        lazy="selectin", order_by="EngagementTerms.version", cascade="all, delete-orphan"
    )

    @property
    def current_terms(self) -> "EngagementTerms | None":
        return self.terms[-1] if self.terms else None


class EngagementTerms(IdMixin, TimestampMixin, Base):
    """Immutable, versioned project terms. A change creates a new version needing acceptance."""

    __tablename__ = "engagement_terms"
    __table_args__ = (UniqueConstraint("membership_id", "version"),)
    membership_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_memberships.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(64), default="expert")
    rate: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(String(3))
    rate_unit: Mapped[str] = mapped_column(String(16), default="hour")
    weekly_hours: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str] = mapped_column(Text, default="")
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
