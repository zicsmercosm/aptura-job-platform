import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin
from app.modules.pools.models import TalentPool
from app.modules.projects.models import Project


class Job(IdMixin, TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "(job_type = 'project' AND project_id IS NOT NULL) OR (job_type = 'evergreen' AND project_id IS NULL)",
            name="ck_job_type_link",
        ),
    )
    job_type: Mapped[str] = mapped_column(String(16))  # project | evergreen
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id"))
    pool_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("talent_pools.id"))
    title: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(String(400), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    requirements: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    skills: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    domain: Mapped[str | None] = mapped_column(String(100))
    pay_min: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    pay_max: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    pay_unit: Mapped[str] = mapped_column(String(16), default="hour")
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    location: Mapped[str] = mapped_column(String(100), default="Remote")
    weekly_hours: Mapped[str | None] = mapped_column(String(40))
    # Structured job description (see jobs.schemas.JobDetails). `description` stays as the free-text overview.
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    visibility: Mapped[str] = mapped_column(String(16), default="public")  # public | internal | invite_only
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))

    project: Mapped[Project | None] = relationship(lazy="joined")
    pool: Mapped[TalentPool | None] = relationship(lazy="joined")
    assessments: Mapped[list["JobAssessment"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="JobAssessment.position"
    )
    interviews: Mapped[list["JobInterview"]] = relationship(
        "JobInterview", lazy="selectin", cascade="all, delete-orphan", order_by="JobInterview.position"
    )


class JobAssessment(IdMixin, Base):
    __tablename__ = "job_assessments"
    __table_args__ = (UniqueConstraint("job_id", "assessment_version_id"),)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    assessment_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assessment_versions.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)
