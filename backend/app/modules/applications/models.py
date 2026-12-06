import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin
from app.modules.assessments.models import AssessmentRequirement
from app.modules.jobs.models import Job


class Application(IdMixin, TimestampMixin, Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("expert_id", "job_id", name="uq_application_expert_job"),)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), default="submitted")
    profile_version: Mapped[int] = mapped_column(Integer)
    cover_note: Mapped[str] = mapped_column(Text, default="")
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(Text)

    job: Mapped[Job] = relationship(lazy="joined")
    requirements: Mapped[list[AssessmentRequirement]] = relationship(
        lazy="selectin", order_by=AssessmentRequirement.position
    )
