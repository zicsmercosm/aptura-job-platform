"""Internal opportunities and sourcing (milestone 3). Additive only: existing jobs stay public.

Revision ID: 0005
Revises: 0004
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: Union[str, Sequence[str], None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.add_column("jobs", sa.Column("visibility", sa.String(16), server_default="public", nullable=False))
    op.create_check_constraint("ck_jobs_visibility", "jobs", "visibility IN ('public', 'internal', 'invite_only')")

    op.create_table("job_invitations",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("job_id", UUID, sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="sent"),
        sa.Column("message", sa.Text, nullable=False, server_default=""),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("invited_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
        sa.UniqueConstraint("job_id", "expert_id", name="uq_job_invitation"),
    )
    op.create_index("ix_job_invitations_job_id", "job_invitations", ["job_id"])
    op.create_index("ix_job_invitations_expert_id", "job_invitations", ["expert_id"])

    op.create_table("campaign_links",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("job_id", UUID, sa.ForeignKey("jobs.id"), nullable=True),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("agency_name", sa.String(120), nullable=True),
        sa.Column("referrer_expert_id", UUID, sa.ForeignKey("expert_profiles.id"), nullable=True),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
        sa.CheckConstraint("channel IN ('inbound', 'outbound', 'referral', 'agency')", name="ck_campaign_links_channel"),
    )
    op.create_index("ix_campaign_links_code", "campaign_links", ["code"], unique=True)
    op.create_index("ix_campaign_links_job_id", "campaign_links", ["job_id"])

    op.create_table("link_visits",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("link_id", UUID, sa.ForeignKey("campaign_links.id"), nullable=False),
        sa.Column("visitor_hash", sa.String(64), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("link_id", "visitor_hash", "day", name="uq_link_visit"),
    )
    op.create_index("ix_link_visits_link_id", "link_visits", ["link_id"])

    op.create_table("attributions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id"), nullable=False),
        sa.Column("job_id", UUID, sa.ForeignKey("jobs.id"), nullable=True),
        sa.Column("application_id", UUID, sa.ForeignKey("applications.id"), nullable=True),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("link_id", UUID, sa.ForeignKey("campaign_links.id"), nullable=True),
        sa.Column("invitation_id", UUID, sa.ForeignKey("job_invitations.id"), nullable=True),
        sa.Column("note", sa.String(200), nullable=True),
        *_ts(),
        sa.UniqueConstraint("expert_id", "job_id", name="uq_attribution_expert_job", postgresql_nulls_not_distinct=True),
    )
    op.create_index("ix_attributions_expert_id", "attributions", ["expert_id"])
    op.create_index("ix_attributions_job_id", "attributions", ["job_id"])
    # Existing applications predate attribution: record them as inbound so the funnel covers them.
    op.execute("""INSERT INTO attributions (id, expert_id, job_id, application_id, channel, note)
                  SELECT gen_random_uuid(), expert_id, job_id, id, 'inbound', 'before attribution tracking'
                  FROM applications ON CONFLICT DO NOTHING""")


def downgrade() -> None:
    for t in ("attributions", "link_visits", "campaign_links", "job_invitations"):
        op.drop_table(t)
    op.drop_constraint("ck_jobs_visibility", "jobs")
    op.drop_column("jobs", "visibility")
