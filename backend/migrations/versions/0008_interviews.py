"""Asynchronous interviews (milestone 6). Additive only.

Revision ID: 0008
Revises: 0007
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: Union[str, Sequence[str], None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.create_table("interview_templates",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("questions", JSONB, nullable=False),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        *_ts(),
    )
    op.create_table("interview_sessions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("template_id", UUID, sa.ForeignKey("interview_templates.id"), nullable=False),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id"), nullable=False),
        sa.Column("application_id", UUID, sa.ForeignKey("applications.id"), nullable=True),
        sa.Column("questions", JSONB, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="invited"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("answers", JSONB, nullable=False, server_default="{}"),
        sa.Column("evaluation", JSONB, nullable=True),
        sa.Column("outcome", sa.String(16), nullable=True),
        sa.Column("decision_scores", JSONB, nullable=True),
        sa.Column("decision_reason", sa.Text, nullable=True),
        sa.Column("decided_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invited_by", UUID, sa.ForeignKey("users.id"), nullable=True),
        *_ts(),
    )
    op.create_index("ix_interview_sessions_expert_id", "interview_sessions", ["expert_id"])
    op.create_table("interview_audio",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("session_id", UUID, sa.ForeignKey("interview_sessions.id"), nullable=False),
        sa.Column("question_id", sa.String(64), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        sa.Column("storage_key", sa.String(300), nullable=False),
        *_ts(),
    )
    op.create_index("ix_interview_audio_session_id", "interview_audio", ["session_id"])


def downgrade() -> None:
    for t in ("interview_audio", "interview_sessions", "interview_templates"):
        op.drop_table(t)
