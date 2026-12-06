import uuid

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin


class TalentPool(IdMixin, TimestampMixin, Base):
    """A named collection of qualified experts, e.g. 'Clinical AI evaluators'. A job is not a pool."""

    __tablename__ = "talent_pools"
    name: Mapped[str] = mapped_column(String(160), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")


class PoolMembership(IdMixin, TimestampMixin, Base):
    __tablename__ = "pool_memberships"
    __table_args__ = (UniqueConstraint("pool_id", "expert_id"),)
    pool_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("talent_pools.id", ondelete="CASCADE"), index=True)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(64))  # application | manual
    source_ref: Mapped[uuid.UUID | None] = mapped_column()
    added_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
