"""Assessment intelligence and compliance controls (milestone 1).

Additive: existing assessment versions become status 'published' (they were already immutable and in use).
New tables: reference files, deliverable uploads, pilot reviews, attempt grants, acknowledgements, support
requests and AI call usage.

Revision ID: 0003
Revises: 0002
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.add_column("assessment_versions", sa.Column("status", sa.String(16), server_default="published", nullable=False))
    op.add_column("assessment_versions", sa.Column("published_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("assessment_versions", sa.Column("published_by", UUID, sa.ForeignKey("users.id"), nullable=True))
    op.add_column("assessment_versions", sa.Column("deliverables", JSONB, server_default="[]", nullable=False))
    op.add_column("assessment_versions", sa.Column("policy", JSONB, server_default="{}", nullable=False))
    op.add_column("assessment_versions", sa.Column("generation", JSONB, nullable=True))
    op.execute("UPDATE assessment_versions SET published_at = created_at")

    op.create_table("assessment_files",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("version_id", UUID, sa.ForeignKey("assessment_versions.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("filename", sa.String(255), nullable=False), sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("storage_key", sa.String(400), nullable=False), sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False), sa.Column("uploaded_by", UUID, sa.ForeignKey("users.id")), *_ts())
    op.create_table("attempt_files",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("attempt_id", UUID, sa.ForeignKey("assessment_attempts.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("question_id", sa.String(40), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False), sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("storage_key", sa.String(400), nullable=False), sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False), *_ts())
    op.create_table("assessment_pilot_reviews",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("version_id", UUID, sa.ForeignKey("assessment_versions.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("invited_by", UUID, sa.ForeignKey("users.id")), sa.Column("status", sa.String(16), nullable=False),
        sa.Column("clarity_rating", sa.Integer), sa.Column("difficulty_rating", sa.Integer), sa.Column("feedback", sa.Text),
        sa.Column("submitted_at", sa.DateTime(timezone=True)), *_ts(),
        sa.UniqueConstraint("version_id", "expert_id"))
    op.create_table("assessment_attempt_grants",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("version_id", UUID, sa.ForeignKey("assessment_versions.id"), nullable=False, index=True),
        sa.Column("extra", sa.Integer, nullable=False), sa.Column("reason", sa.Text, nullable=False),
        sa.Column("granted_by", UUID, sa.ForeignKey("users.id")), *_ts())
    op.create_table("acknowledgements",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("kind", sa.String(32), nullable=False), sa.Column("version", sa.String(32), nullable=False),
        sa.Column("subject_id", UUID), sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=False), *_ts(),
        sa.UniqueConstraint("user_id", "kind", "version", "subject_id", name="uq_acknowledgement"))
    op.create_table("support_requests",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("category", sa.String(32), nullable=False), sa.Column("message", sa.Text, nullable=False),
        sa.Column("context", JSONB, server_default="{}", nullable=False), sa.Column("status", sa.String(16), nullable=False),
        sa.Column("resolved_by", UUID, sa.ForeignKey("users.id")), sa.Column("resolution", sa.Text),
        sa.Column("resolved_at", sa.DateTime(timezone=True)), *_ts())
    op.create_table("ai_calls",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("capability", sa.String(48), nullable=False, index=True), sa.Column("provider", sa.String(24), nullable=False),
        sa.Column("model", sa.String(120)), sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False), sa.Column("error_kind", sa.String(48)),
        sa.Column("prompt_tokens", sa.Integer), sa.Column("completion_tokens", sa.Integer),
        sa.Column("cost_usd", sa.Numeric(12, 6)), sa.Column("latency_ms", sa.Integer),
        sa.Column("subject_type", sa.String(48)), sa.Column("subject_id", UUID), *_ts())


def downgrade() -> None:
    for t in ("ai_calls", "support_requests", "acknowledgements", "assessment_attempt_grants", "assessment_pilot_reviews",
              "attempt_files", "assessment_files"):
        op.drop_table(t)
    for c in ("generation", "policy", "deliverables", "published_by", "published_at", "status"):
        op.drop_column("assessment_versions", c)
