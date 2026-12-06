"""Job invitations, campaign/referral/agency links, link visits and attribution.

Links carry attribution only: they never grant access to a job. Visibility is decided by access.py alone."""
import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin

CHANNELS = ("inbound", "outbound", "referral", "agency")


class JobInvitation(IdMixin, TimestampMixin, Base):
    """A targeted invitation (outbound). For an invite_only job it is the only way to see and apply."""

    __tablename__ = "job_invitations"
    __table_args__ = (UniqueConstraint("job_id", "expert_id", name="uq_job_invitation"),)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), index=True)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="sent")  # sent | viewed | applied | declined | revoked
    message: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str | None] = mapped_column(Text)  # why ops invited (e.g. matched skills), shown to ops only
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CampaignLink(IdMixin, TimestampMixin, Base):
    __tablename__ = "campaign_links"
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)  # random, unguessable
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id"), index=True)  # None = general sign-up link
    channel: Mapped[str] = mapped_column(String(16))  # inbound (campaign) | outbound | referral | agency
    label: Mapped[str] = mapped_column(String(120))
    agency_name: Mapped[str | None] = mapped_column(String(120))
    referrer_expert_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("expert_profiles.id"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LinkVisit(IdMixin, Base):
    """One per link, anonymous visitor key and day. The key is a hash of a random browser id; no IP or user agent."""

    __tablename__ = "link_visits"
    __table_args__ = (UniqueConstraint("link_id", "visitor_hash", "day", name="uq_link_visit"),)
    link_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaign_links.id"), index=True)
    visitor_hash: Mapped[str] = mapped_column(String(64))
    day: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Attribution(IdMixin, TimestampMixin, Base):
    """Source of a sign-up (job_id None) or an application, decided server-side once and never overwritten."""

    __tablename__ = "attributions"
    __table_args__ = (UniqueConstraint("expert_id", "job_id", name="uq_attribution_expert_job", postgresql_nulls_not_distinct=True),)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id"), index=True)
    application_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("applications.id"))
    channel: Mapped[str] = mapped_column(String(16))
    link_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campaign_links.id"))
    invitation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("job_invitations.id"))
    note: Mapped[str | None] = mapped_column(String(200))
