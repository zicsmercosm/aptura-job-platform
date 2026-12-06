"""Weekly availability and workforce planning (milestone 2). Additive only.

Revision ID: 0004
Revises: 0003
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: Union[str, Sequence[str], None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.create_table("weekly_availability",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id"), nullable=False),
        sa.Column("week_start", sa.Date, nullable=False),
        sa.Column("declared_minutes", sa.Integer, nullable=True),
        sa.Column("baseline_commitment_minutes", sa.Integer, nullable=False, server_default="0"),
        sa.Column("source", sa.String(24), nullable=False, server_default="unknown"),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("late", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("review_status", sa.String(16), nullable=False, server_default="none"),
        sa.Column("review_reason", sa.Text, nullable=True),
        sa.Column("review_note", sa.Text, nullable=True),
        sa.Column("reviewed_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("history", JSONB, nullable=False, server_default="[]"),
        *_ts(),
        sa.UniqueConstraint("expert_id", "week_start", name="uq_availability_expert_week"),
        sa.CheckConstraint("declared_minutes IS NULL OR declared_minutes BETWEEN 0 AND 4800", name="ck_availability_minutes"),
    )
    op.create_index("ix_weekly_availability_expert_id", "weekly_availability", ["expert_id"])
    op.create_index("ix_weekly_availability_week_start", "weekly_availability", ["week_start"])

    op.create_table("staffing_requests",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("week_start", sa.Date, nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("minutes", sa.Integer, nullable=False),
        sa.Column("skills", postgresql.ARRAY(sa.String), nullable=False, server_default="{}"),
        sa.Column("urgency", sa.String(16), nullable=False, server_default="normal"),
        sa.Column("role", sa.String(64), nullable=True),
        sa.Column("notes", sa.Text, nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        *_ts(),
        sa.CheckConstraint("minutes > 0", name="ck_staffing_minutes"),
    )
    op.create_index("ix_staffing_requests_project_id", "staffing_requests", ["project_id"])

    op.create_table("allocation_reservations",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("staffing_request_id", UUID, sa.ForeignKey("staffing_requests.id"), nullable=False),
        sa.Column("membership_id", UUID, sa.ForeignKey("project_memberships.id"), nullable=False),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id"), nullable=False),
        sa.Column("week_start", sa.Date, nullable=False),
        sa.Column("minutes", sa.Integer, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="offered"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("offered_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        *_ts(),
        sa.CheckConstraint("minutes > 0", name="ck_reservation_minutes"),
    )
    op.create_index("ix_allocation_reservations_staffing_request_id", "allocation_reservations", ["staffing_request_id"])
    op.create_index("ix_allocation_reservations_expert_id", "allocation_reservations", ["expert_id"])
    op.create_index("ix_allocation_reservations_week_start", "allocation_reservations", ["week_start"])

    op.create_table("weekly_allocations",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("membership_id", UUID, sa.ForeignKey("project_memberships.id"), nullable=False),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id"), nullable=False),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("week_start", sa.Date, nullable=False),
        sa.Column("minutes", sa.Integer, nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("source_ref", sa.String(64), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="committed"),
        sa.Column("terms_version", sa.Integer, nullable=True),
        sa.Column("released_reason", sa.Text, nullable=True),
        *_ts(),
        sa.UniqueConstraint("membership_id", "week_start", "source_ref", name="uq_allocation_membership_week_ref"),
        sa.CheckConstraint("minutes > 0", name="ck_allocation_minutes"),
    )
    op.create_index("ix_weekly_allocations_membership_id", "weekly_allocations", ["membership_id"])
    op.create_index("ix_weekly_allocations_expert_id", "weekly_allocations", ["expert_id"])
    op.create_index("ix_weekly_allocations_project_id", "weekly_allocations", ["project_id"])
    op.create_index("ix_weekly_allocations_week_start", "weekly_allocations", ["week_start"])

    op.create_table("scheduled_runs",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("job", sa.String(48), nullable=False),
        sa.Column("period_key", sa.String(96), nullable=False),
        sa.Column("ran_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result", JSONB, nullable=False, server_default="{}"),
        sa.UniqueConstraint("job", "period_key", name="uq_scheduled_run"),
    )


def downgrade() -> None:
    for t in ("scheduled_runs", "weekly_allocations", "allocation_reservations", "staffing_requests", "weekly_availability"):
        op.drop_table(t)
