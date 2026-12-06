"""Earnings and performance visibility (milestone 5). Additive only: existing projects default to weekly payment.

Revision ID: 0007
Revises: 0006
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: Union[str, Sequence[str], None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.add_column("projects", sa.Column("payment_frequency", sa.String(16), server_default="weekly", nullable=False))
    op.add_column("projects", sa.Column("monthly_cutoff_day", sa.Integer, server_default="25", nullable=False))
    op.create_check_constraint("ck_projects_payment", "projects",
                               "payment_frequency IN ('weekly', 'monthly') AND monthly_cutoff_day BETWEEN 1 AND 28")

    op.create_table("work_records",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("membership_id", UUID, sa.ForeignKey("project_memberships.id"), nullable=False),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id"), nullable=False),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("week_start", sa.Date, nullable=False),
        sa.Column("minutes", sa.Integer, nullable=True),
        sa.Column("units", sa.Integer, nullable=True),
        sa.Column("rate", sa.Numeric(10, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("rate_unit", sa.String(16), nullable=False),
        sa.Column("terms_version", sa.Integer, nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("payment_frequency", sa.String(16), nullable=False),
        sa.Column("monthly_cutoff_day", sa.Integer, nullable=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("external_ref", sa.String(120), nullable=True, unique=True),
        sa.Column("provenance", JSONB, nullable=False, server_default="{}"),
        sa.Column("status", sa.String(16), nullable=False, server_default="submitted"),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.Text, nullable=True),
        *_ts(),
        sa.UniqueConstraint("membership_id", "week_start", name="uq_work_record_membership_week"),
        sa.CheckConstraint("amount >= 0", name="ck_work_records_amount"),
    )
    for c in ("membership_id", "expert_id", "project_id", "week_start"):
        op.create_index(f"ix_work_records_{c}", "work_records", [c])

    op.create_table("payouts",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id"), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("frequency", sa.String(16), nullable=False),
        sa.Column("period_key", sa.String(32), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("prepared_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processing_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payment_reference", sa.String(120), nullable=True),
        *_ts(),
    )
    op.create_index("ix_payouts_expert_id", "payouts", ["expert_id"])
    op.create_table("payout_items",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("payout_id", UUID, sa.ForeignKey("payouts.id"), nullable=False),
        sa.Column("work_record_id", UUID, sa.ForeignKey("work_records.id"), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.UniqueConstraint("work_record_id", name="uq_payout_item_record"),
    )
    op.create_index("ix_payout_items_payout_id", "payout_items", ["payout_id"])

    op.create_table("performance_feedback",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("membership_id", UUID, sa.ForeignKey("project_memberships.id"), nullable=False),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id"), nullable=False),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("week_start", sa.Date, nullable=True),
        sa.Column("rating", sa.Integer, nullable=True),
        sa.Column("quality_score", sa.Integer, nullable=True),
        sa.Column("comments", sa.Text, nullable=False, server_default=""),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("provenance", JSONB, nullable=False, server_default="{}"),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("visible_to_expert", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("published_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        *_ts(),
        sa.CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 5", name="ck_feedback_rating"),
    )
    op.create_index("ix_performance_feedback_membership_id", "performance_feedback", ["membership_id"])
    op.create_index("ix_performance_feedback_expert_id", "performance_feedback", ["expert_id"])


def downgrade() -> None:
    for t in ("performance_feedback", "payout_items", "payouts", "work_records"):
        op.drop_table(t)
    op.drop_constraint("ck_projects_payment", "projects")
    op.drop_column("projects", "monthly_cutoff_day")
    op.drop_column("projects", "payment_frequency")
