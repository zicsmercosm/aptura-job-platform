"""Weekly availability, allocations, staffing requests and reservations, and scheduler runs.

Minutes are stored as integers. A week is identified by its operational start date (a Saturday in the operational
timezone); instants are stored in UTC."""
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin

SOURCES = ("confirmed_same", "confirmed_increase", "confirmed_decrease", "carried_forward", "unknown")


class WeeklyAvailability(IdMixin, TimestampMixin, Base):
    """An expert's declared total capacity for one operational week. Also the row that serialises every capacity
    change for that expert/week (offers, acceptances, confirmations lock it)."""

    __tablename__ = "weekly_availability"
    __table_args__ = (UniqueConstraint("expert_id", "week_start", name="uq_availability_expert_week"),)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    week_start: Mapped[date] = mapped_column(Date, index=True)
    declared_minutes: Mapped[int | None] = mapped_column(Integer)  # None = unknown (never treated as zero)
    baseline_commitment_minutes: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(24), default="unknown")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    late: Mapped[bool] = mapped_column(Boolean, default=False)  # changed after the week had started
    review_status: Mapped[str] = mapped_column(String(16), default="none")  # none | needs_review | resolved
    review_reason: Mapped[str | None] = mapped_column(Text)
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    history: Mapped[list] = mapped_column(JSONB, default=list)  # earlier declarations, oldest first


class WeeklyAllocation(IdMixin, TimestampMixin, Base):
    """Agreed minutes for one membership in one week. kind=recurring rows are carried forward from accepted
    engagement terms (one per membership/week); kind=one_off rows come from an accepted staffing offer."""

    __tablename__ = "weekly_allocations"
    __table_args__ = (UniqueConstraint("membership_id", "week_start", "source_ref", name="uq_allocation_membership_week_ref"),)
    membership_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_memberships.id"), index=True)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    week_start: Mapped[date] = mapped_column(Date, index=True)
    minutes: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))  # recurring | one_off
    source_ref: Mapped[str] = mapped_column(String(64))  # "recurring" or "reservation:<id>"
    state: Mapped[str] = mapped_column(String(16), default="committed")  # committed | released
    terms_version: Mapped[int | None] = mapped_column(Integer)
    released_reason: Mapped[str | None] = mapped_column(Text)


class StaffingRequest(IdMixin, TimestampMixin, Base):
    __tablename__ = "staffing_requests"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    week_start: Mapped[date] = mapped_column(Date)
    mode: Mapped[str] = mapped_column(String(16))  # incremental (extra minutes) | target (project total)
    minutes: Mapped[int] = mapped_column(Integer)
    tasks: Mapped[int | None] = mapped_column(Integer)  # demand given in tasks (task-based projects); minutes stay the unit
    skills: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    urgency: Mapped[str] = mapped_column(String(16), default="normal")  # normal | urgent
    role: Mapped[str | None] = mapped_column(String(64))
    notes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(24), default="open")  # open | partially_filled | filled | closed | cancelled
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    # Staffing-interest opportunity. Experts outside the project see only the title/summary, never the project.
    opportunity_title: Mapped[str | None] = mapped_column(String(160))
    opportunity_summary: Mapped[str | None] = mapped_column(Text)
    advertised_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))  # indicative, for experts not yet engaged
    advertised_currency: Mapped[str | None] = mapped_column(String(3))
    rate_unit: Mapped[str | None] = mapped_column(String(16))  # hour | task | fixed
    response_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    project = relationship("Project", lazy="joined")


class AllocationReservation(IdMixin, TimestampMixin, Base):
    """Capacity held for an outstanding offer of extra hours; released on decline, expiry or cancellation."""

    __tablename__ = "allocation_reservations"
    staffing_request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("staffing_requests.id"), index=True)
    membership_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_memberships.id"))
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    week_start: Mapped[date] = mapped_column(Date, index=True)
    minutes: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="offered")  # offered | accepted | declined | expired | released
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    offered_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))

    request = relationship(StaffingRequest, lazy="joined")


class StaffingInterest(IdMixin, TimestampMixin, Base):
    """An expert's response to a staffing opportunity: how many extra minutes they'd like to work that week.

    Interest is never capacity: it reserves nothing and allocates nothing. Ops turn it into an offer (an
    AllocationReservation, through the existing validated offer path) and only the expert's acceptance commits hours.
    One row per expert, request and week (re-targeting or re-answering updates the same row; earlier states go to
    history).

    status: awaiting_response | interested | declined | withdrawn | offer_issued | accepted | expired
    cohort (why the expert was targeted): member | existing_expert | talent_pool | unconfirmed | needs_qualification"""

    __tablename__ = "staffing_interests"
    __table_args__ = (UniqueConstraint("staffing_request_id", "expert_id", "week_start", name="uq_staffing_interest"),)
    staffing_request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("staffing_requests.id"), index=True)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    week_start: Mapped[date] = mapped_column(Date)
    cohort: Mapped[str] = mapped_column(String(24))
    membership_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("project_memberships.id"))
    status: Mapped[str] = mapped_column(String(24), default="awaiting_response")
    interested_minutes: Mapped[int | None] = mapped_column(Integer)
    confirmed_total_minutes: Mapped[int | None] = mapped_column(Integer)  # set only when the expert confirmed it
    # Compensation snapshot shown to the expert when they responded (engagement terms or advertised, indicative).
    rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    rate_unit: Mapped[str | None] = mapped_column(String(16))
    min_minutes_per_task: Mapped[int | None] = mapped_column(Integer)  # snapshot, task-based estimates only
    max_minutes_per_task: Mapped[int | None] = mapped_column(Integer)
    rate_basis: Mapped[str | None] = mapped_column(String(24))  # engagement_terms | advertised | none
    targeted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("allocation_reservations.id"))
    history: Mapped[list] = mapped_column(JSONB, default=list)

    request = relationship(StaffingRequest, lazy="joined")


class ScheduledRun(IdMixin, Base):
    """One row per (job, period key): the scheduler's idempotency record."""

    __tablename__ = "scheduled_runs"
    __table_args__ = (UniqueConstraint("job", "period_key", name="uq_scheduled_run"),)
    job: Mapped[str] = mapped_column(String(48))
    period_key: Mapped[str] = mapped_column(String(96))
    ran_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict] = mapped_column(JSONB, default=dict)
