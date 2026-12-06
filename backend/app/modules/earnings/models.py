"""Work records, payouts and performance feedback. Visibility and tracking only: no banking details are stored and
no payment is executed; 'paid' records an external reference entered by ops."""
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin


class WorkRecord(IdMixin, TimestampMixin, Base):
    """One membership's work for one operational week, from exactly one source (no double counting).
    Rate, currency, unit, terms version and payment policy are snapshotted when the record is created."""

    __tablename__ = "work_records"
    __table_args__ = (UniqueConstraint("membership_id", "week_start", name="uq_work_record_membership_week"),)
    membership_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_memberships.id"), index=True)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    week_start: Mapped[date] = mapped_column(Date, index=True)
    minutes: Mapped[int | None] = mapped_column(Integer)
    units: Mapped[int | None] = mapped_column(Integer)  # tasks, for per-task rates
    rate: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(String(3))
    rate_unit: Mapped[str] = mapped_column(String(16))
    terms_version: Mapped[int] = mapped_column(Integer)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    payment_frequency: Mapped[str] = mapped_column(String(16))  # weekly | monthly | on_acceptance (snapshot)
    monthly_cutoff_day: Mapped[int | None] = mapped_column(Integer)  # snapshot, monthly only
    source: Mapped[str] = mapped_column(String(32))  # manual | mock_task_platform
    external_ref: Mapped[str | None] = mapped_column(String(120), unique=True)
    provenance: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="submitted")  # submitted | approved | rejected
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(Text)


class Payout(IdMixin, TimestampMixin, Base):
    """A batch of approved work for one expert, currency and payment period. Never mixes currencies."""

    __tablename__ = "payouts"
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    currency: Mapped[str] = mapped_column(String(3))
    frequency: Mapped[str] = mapped_column(String(16))
    period_key: Mapped[str] = mapped_column(String(64))  # week:2026-12-05 | month:2026-12 | accepted:<week>:<record>
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | approved | processing | paid
    prepared_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payment_reference: Mapped[str | None] = mapped_column(String(120))  # external reference only, never bank details


class PayoutItem(IdMixin, Base):
    __tablename__ = "payout_items"
    __table_args__ = (UniqueConstraint("work_record_id", name="uq_payout_item_record"),)
    payout_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payouts.id"), index=True)
    work_record_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_records.id"))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))


class PerformanceFeedback(IdMixin, TimestampMixin, Base):
    __tablename__ = "performance_feedback"
    membership_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_memberships.id"), index=True)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"))
    week_start: Mapped[date | None] = mapped_column(Date)
    rating: Mapped[int | None] = mapped_column(Integer)  # 1-5
    quality_score: Mapped[int | None] = mapped_column(Integer)  # 0-100, if a source provides one
    comments: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(32))  # ops | mock_task_platform
    provenance: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | published
    visible_to_expert: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    published_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
