"""Who may manage which project, and which platform-level tasks an ops user has been delegated.

Roles (expert, ops, admin) are unchanged. An ops user sees and changes only the projects they hold an active assignment
for; an admin sees everything. Rows are never deleted: revoking sets revoked_at, so the history of who could manage a
project, and who granted or removed it, stays queryable next to the audit log."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin


class OpsProjectAssignment(IdMixin, TimestampMixin, Base):
    __tablename__ = "ops_project_assignments"
    __table_args__ = (
        # At most one active assignment per user and project; revoked rows are history.
        Index("uq_active_ops_assignment", "user_id", "project_id", unique=True,
              postgresql_where=text("revoked_at IS NULL")),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    # manager: day-to-day operations of the project. Compliance and finance safeguards apply on top of this.
    role: Mapped[str] = mapped_column(String(32), default="manager")
    granted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    note: Mapped[str] = mapped_column(Text, default="")
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(Text)


class OpsPermission(IdMixin, TimestampMixin, Base):
    """A platform-level task delegated to an ops user (admins hold every permission implicitly)."""

    __tablename__ = "ops_permissions"
    __table_args__ = (
        Index("uq_active_ops_permission", "user_id", "permission", unique=True,
              postgresql_where=text("revoked_at IS NULL")),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    permission: Mapped[str] = mapped_column(String(48))
    granted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
