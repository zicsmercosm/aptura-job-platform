import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin


class Offer(IdMixin, TimestampMixin, Base):
    """Platform admission offer: qualifies the expert for work; it does not guarantee an engagement."""

    __tablename__ = "offers"
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    application_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("applications.id"))
    status: Mapped[str] = mapped_column(String(16), default="sent")
    rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    rate_unit: Mapped[str] = mapped_column(String(16), default="hour")
    terms: Mapped[str] = mapped_column(Text, default="")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class IdentityVerification(IdMixin, TimestampMixin, Base):
    """Manual review of a (synthetic, in the trial) ID document. No biometric claim is made."""

    __tablename__ = "identity_verifications"
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    provider: Mapped[str] = mapped_column(String(32), default="manual")
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | verified | rejected
    document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("expert_documents.id"))
    document_type: Mapped[str] = mapped_column(String(32), default="passport")
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ContractTemplate(IdMixin, TimestampMixin, Base):
    __tablename__ = "contract_templates"
    __table_args__ = (UniqueConstraint("kind", "version"),)
    kind: Mapped[str] = mapped_column(String(16), default="msa")
    name: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer)
    body: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)


class SignedContract(IdMixin, TimestampMixin, Base):
    __tablename__ = "signed_contracts"
    __table_args__ = (UniqueConstraint("expert_id", "template_id"),)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id"), index=True)
    template_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("contract_templates.id"))
    template_sha256: Mapped[str] = mapped_column(String(64))
    typed_name: Mapped[str] = mapped_column(String(200))
    consent_text: Mapped[str] = mapped_column(Text)
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(400))
