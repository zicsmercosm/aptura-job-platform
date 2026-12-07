"""Project Hub: ops-managed content for a project's team. Access is membership-based."""
import uuid

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin

KINDS = ("introduction", "instructions", "document", "video", "faq", "announcement", "external_workspace",
         "working_policy", "payment_policy", "example", "training")


class ProjectResource(IdMixin, TimestampMixin, Base):
    __tablename__ = "project_resources"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str | None] = mapped_column(String(500))  # video / external workspace (https only)
    # Document files
    filename: Mapped[str | None] = mapped_column(String(255))
    content_type: Mapped[str | None] = mapped_column(String(120))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    storage_key: Mapped[str | None] = mapped_column(String(300))
    # "team": assigned members only; "invitees": also people invited to the project (e.g. introduction, policies)
    audience: Mapped[str] = mapped_column(String(16), default="team")
    position: Mapped[int] = mapped_column(Integer, default=0)
    published: Mapped[bool] = mapped_column(Boolean, default=True)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
