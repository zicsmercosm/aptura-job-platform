import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin


class Notification(IdMixin, TimestampMixin, Base):
    __tablename__ = "notifications"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str | None] = mapped_column(String(300))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The project an ops notification is about (None: platform-level or an expert's own); used to scope ops inboxes.
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    # A pre-scoping ops notification whose project couldn't be worked out (migration 0015): admins only. The server
    # default is true (0016): a write from pre-scoping code, which doesn't know this column, is quarantined too.
    scope_unresolved: Mapped[bool] = mapped_column(Boolean, default=False, server_default="true")
    # A platform-level ops notification's audience (the platform permission it was sent for, migration 0017):
    # rechecked when the inbox is read, so a former holder stops seeing it.
    required_permission: Mapped[str | None] = mapped_column(String(64))
