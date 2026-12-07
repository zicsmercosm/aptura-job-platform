import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin


class ProposalForm(IdMixin, TimestampMixin, Base):
    """A project-specific, multi-step proposal form. Drafts are editable; a published version is immutable and a change
    is a new version. Structure only (sections, typed fields, roles, categories, policy): no code or expressions.

    sections: [{id, title, description, fields: [{id, type, label, help, required, options, min, max, max_words, prefill}]}]
    roles: [{id, label, required_assessment_version_ids}]   categories: [{id, label, quota}]
    """

    __tablename__ = "proposal_forms"
    __table_args__ = (UniqueConstraint("project_id", "version", name="uq_proposal_form_version"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | published | closed
    title: Mapped[str] = mapped_column(String(200))
    instructions: Mapped[str] = mapped_column(Text, default="")
    sections: Mapped[list] = mapped_column(JSONB)
    roles: Mapped[list] = mapped_column(JSONB, default=list)
    categories: Mapped[list] = mapped_column(JSONB, default=list)
    max_open_per_expert: Mapped[int] = mapped_column(Integer, default=2)
    policy: Mapped[dict] = mapped_column(JSONB, default=dict)  # {rules, declarations}
    # Candidate-facing guidance set by ops: purpose, deliverables, submission requirements, approved examples,
    # permitted tools, deadline. Versioned with the form.
    guidance: Mapped[dict] = mapped_column(JSONB, default=dict)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class Proposal(IdMixin, TimestampMixin, Base):
    """An expert's project-specific proposal. Separate from qualification (assessments) and from task execution (work
    records): accepting a proposal never creates an assessment pass or a project assignment."""

    __tablename__ = "proposals"
    form_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("proposal_forms.id"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(40))
    category: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | submitted | accepted | rejected | withdrawn
    answers: Mapped[dict] = mapped_column(JSONB, default=dict)
    prefilled: Mapped[list] = mapped_column(JSONB, default=list)  # field ids prefilled from the profile
    draft_saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    form: Mapped[ProposalForm] = relationship(lazy="joined")


class ProposalFile(IdMixin, TimestampMixin, Base):
    """A file uploaded for a proposal's file field. Stored privately like assessment deliverables; only the expert and
    ops can open it, and it is never sent to a model."""
    __tablename__ = "proposal_files"
    proposal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"), index=True)
    field_id: Mapped[str] = mapped_column(String(40))
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    storage_key: Mapped[str] = mapped_column(String(400))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
