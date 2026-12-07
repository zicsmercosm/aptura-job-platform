import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin


class Acknowledgement(IdMixin, TimestampMixin, Base):
    """A record that a user was shown (and acknowledged) one version of a notice or policy. It is evidence of
    information given, not consent and not a lawful basis for processing."""

    __tablename__ = "acknowledgements"
    __table_args__ = (UniqueConstraint("user_id", "kind", "version", "subject_id", name="uq_acknowledgement"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # privacy_notice | ai_processing | assessment_policy
    version: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # e.g. the assessment version
    text_sha256: Mapped[str] = mapped_column(String(64))
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SupportRequest(IdMixin, TimestampMixin, Base):
    """A route to a person: assessment adjustments, payment questions, anything the assistant can't answer."""

    __tablename__ = "support_requests"
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    # The project the request is about, when the expert chose one they belong to (None: unassigned, platform support).
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    category: Mapped[str] = mapped_column(String(32))  # assessment_adjustment | payment | project | technical | other
    message: Mapped[str] = mapped_column(Text)
    context: Mapped[dict] = mapped_column(JSONB, default=dict)  # route, related ids; never documents
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | resolved
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProjectPolicy(IdMixin, TimestampMixin, Base):
    """One version of a project's compliance policy. A change is a new version; earlier versions are kept, and every
    declaration names the version it was made against. Rules can only make the platform policy stricter."""

    __tablename__ = "project_policies"
    __table_args__ = (UniqueConstraint("project_id", "version", name="uq_project_policy_version"),)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    rules: Mapped[dict] = mapped_column(JSONB, default=dict)
    declarations: Mapped[list] = mapped_column(JSONB, default=list)  # [{id, text}]
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    # Which approved templates the version was built from, and which workflows it applies to.
    template_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), default=list)
    applies_to: Mapped[list[str]] = mapped_column(
        ARRAY(String), default=lambda: ["proposals", "assessments", "interviews", "onboarding", "staffing"])
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SubmissionDeclaration(IdMixin, TimestampMixin, Base):
    """A declaration a person made for one submission or engagement, against one policy version. The exact text is
    hashed, so a later wording change never rewrites what was declared."""

    __tablename__ = "submission_declarations"
    __table_args__ = (UniqueConstraint("subject_type", "subject_id", "policy_id", "policy_version", "declaration_id",
                                       name="uq_submission_declaration"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    subject_type: Mapped[str] = mapped_column(String(32))  # attempt | proposal | membership
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    policy_id: Mapped[str] = mapped_column(String(80))
    policy_version: Mapped[str] = mapped_column(String(32))
    declaration_id: Mapped[str] = mapped_column(String(64))
    text_sha256: Mapped[str] = mapped_column(String(64))
    declared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PolicyTemplate(IdMixin, TimestampMixin, Base):
    """An approved, reusable set of project policy options (rules and declaration wording) with a plain-language
    explanation. Versioned: a material change is a new version and older versions stay readable for audit.
    project_id set: an approved custom request, usable by that project only."""

    __tablename__ = "policy_templates"
    __table_args__ = (UniqueConstraint("key", "version", name="uq_policy_template_version"),)
    key: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(160))
    summary: Mapped[str] = mapped_column(Text, default="")
    explanation: Mapped[str] = mapped_column(Text, default="")
    rules: Mapped[dict] = mapped_column(JSONB, default=dict)
    declarations: Mapped[list] = mapped_column(JSONB, default=list)  # [{id, text}]
    applies_to: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    recommended_for: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)  # skills/domains it suits
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | approved | retired
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProjectPolicyDraft(IdMixin, TimestampMixin, Base):
    """A project's policy being configured from approved templates. Publishing turns it into a new ProjectPolicy
    version; the draft itself is never binding."""

    __tablename__ = "project_policy_drafts"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    based_on_version: Mapped[int | None] = mapped_column(Integer)
    template_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), default=list)
    applies_to: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | published | discarded
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    published_policy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("project_policies.id"))


class PolicyRequest(IdMixin, TimestampMixin, Base):
    """A project's request for a policy no approved template covers. A compliance owner approves it (it becomes a
    project-only template) or rejects it; nothing in it is enforced before approval."""

    __tablename__ = "policy_requests"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(160))
    rationale: Mapped[str] = mapped_column(Text, default="")
    rules: Mapped[dict] = mapped_column(JSONB, default=dict)
    declarations: Mapped[list] = mapped_column(JSONB, default=list)
    applies_to: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    ai_drafted: Mapped[bool] = mapped_column(Boolean, default=False)  # wording suggested by the assistant
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | approved | rejected | withdrawn
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    template_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("policy_templates.id"))
