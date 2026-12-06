"""Shared compliance policies and declarations, submission integrity signals, project proposals. Additive only.

Revision ID: 0009
Revises: 0008
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: Union[str, Sequence[str], None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.create_table("project_policies",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("rules", JSONB, nullable=False, server_default="{}"),
        sa.Column("declarations", JSONB, nullable=False, server_default="[]"),
        sa.Column("notes", sa.Text, nullable=False, server_default=""),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        *_ts(),
        sa.UniqueConstraint("project_id", "version", name="uq_project_policy_version"),
    )
    op.create_index("ix_project_policies_project_id", "project_policies", ["project_id"])
    op.create_table("submission_declarations",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject_type", sa.String(32), nullable=False),
        sa.Column("subject_id", UUID, nullable=False),
        sa.Column("policy_id", sa.String(80), nullable=False),
        sa.Column("policy_version", sa.String(32), nullable=False),
        sa.Column("declaration_id", sa.String(64), nullable=False),
        sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.Column("declared_at", sa.DateTime(timezone=True), nullable=False),
        *_ts(),
        sa.UniqueConstraint("subject_type", "subject_id", "policy_id", "policy_version", "declaration_id",
                            name="uq_submission_declaration"),
    )
    op.create_index("ix_submission_declarations_user_id", "submission_declarations", ["user_id"])
    op.create_index("ix_submission_declarations_subject_id", "submission_declarations", ["subject_id"])
    op.create_table("submission_signals",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("subject_type", sa.String(16), nullable=False),
        sa.Column("subject_id", UUID, nullable=False),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("details", JSONB, nullable=False, server_default="{}"),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("visible_to_expert", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("shared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expert_response", sa.Text, nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.Text, nullable=True),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        *_ts(),
    )
    op.create_index("ix_submission_signals_subject_id", "submission_signals", ["subject_id"])
    op.create_index("ix_submission_signals_expert_id", "submission_signals", ["expert_id"])
    op.create_table("proposal_forms",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("instructions", sa.Text, nullable=False, server_default=""),
        sa.Column("sections", JSONB, nullable=False),
        sa.Column("roles", JSONB, nullable=False, server_default="[]"),
        sa.Column("categories", JSONB, nullable=False, server_default="[]"),
        sa.Column("max_open_per_expert", sa.Integer, nullable=False, server_default="2"),
        sa.Column("policy", JSONB, nullable=False, server_default="{}"),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        *_ts(),
        sa.UniqueConstraint("project_id", "version", name="uq_proposal_form_version"),
    )
    op.create_index("ix_proposal_forms_project_id", "proposal_forms", ["project_id"])
    op.create_table("proposals",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("form_id", UUID, sa.ForeignKey("proposal_forms.id"), nullable=False),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(40), nullable=False),
        sa.Column("category", sa.String(40), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("answers", JSONB, nullable=False, server_default="{}"),
        sa.Column("prefilled", JSONB, nullable=False, server_default="[]"),
        sa.Column("draft_saved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.Text, nullable=True),
        *_ts(),
    )
    op.create_index("ix_proposals_form_id", "proposals", ["form_id"])
    op.create_index("ix_proposals_project_id", "proposals", ["project_id"])
    op.create_index("ix_proposals_expert_id", "proposals", ["expert_id"])
    op.add_column("assessment_attempts", sa.Column("draft_saved_at", sa.DateTime(timezone=True), nullable=True))
    op.alter_column("payouts", "period_key", type_=sa.String(64), existing_nullable=False)
    # Payment frequency gains "on_acceptance" (each approved record is its own payment period).
    op.drop_constraint("ck_projects_payment", "projects")
    op.create_check_constraint("ck_projects_payment", "projects",
                               "payment_frequency IN ('weekly', 'monthly', 'on_acceptance') AND monthly_cutoff_day BETWEEN 1 AND 28")


def downgrade() -> None:
    op.execute("UPDATE projects SET payment_frequency = 'weekly' WHERE payment_frequency = 'on_acceptance'")
    op.drop_constraint("ck_projects_payment", "projects")
    op.create_check_constraint("ck_projects_payment", "projects",
                               "payment_frequency IN ('weekly', 'monthly') AND monthly_cutoff_day BETWEEN 1 AND 28")
    op.drop_column("assessment_attempts", "draft_saved_at")
    for t in ("proposals", "proposal_forms", "submission_signals", "submission_declarations", "project_policies"):
        op.drop_table(t)
