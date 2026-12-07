"""Live AI interviews (experimental): interview format on versions, session mode, one private room per live session,
and the progressively saved transcript. Additive only; existing interviews stay asynchronous.

Revision ID: 0011
Revises: 0010
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: Union[str, Sequence[str], None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.add_column("interview_versions", sa.Column("format", sa.String(16), nullable=False, server_default="async"))
    op.add_column("interview_versions", sa.Column("max_questions", sa.Integer(), nullable=True))
    op.add_column("interview_versions", sa.Column("interviewer_instructions", sa.Text(), nullable=False, server_default=""))
    op.add_column("interview_sessions", sa.Column("mode", sa.String(16), nullable=True))
    op.create_table(
        "live_interview_rooms",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("session_id", UUID, sa.ForeignKey("interview_sessions.id"), nullable=False, unique=True),
        sa.Column("room_name", sa.String(128), nullable=False, unique=True),
        sa.Column("room_url", sa.String(300), nullable=False),
        sa.Column("transport", sa.String(16), nullable=False, server_default="daily"),
        sa.Column("candidate_user_id", sa.String(36), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="requested", index=True),
        sa.Column("agent_id", sa.String(80), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_requested", sa.String(32), nullable=True),
        sa.Column("end_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("provider_closed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("joins", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_reason", sa.String(32), nullable=True),
        sa.Column("telemetry", JSONB, nullable=False, server_default="{}"),
        sa.Column("events", JSONB, nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "live_agent_heartbeats",
        sa.Column("agent_id", sa.String(80), primary_key=True),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("running", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_table(
        "interview_transcript_segments",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("session_id", UUID, sa.ForeignKey("interview_sessions.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("speaker", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("question_id", sa.String(64), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stt_confidence", sa.Float(), nullable=True),
        sa.Column("uncertain", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("interrupted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("session_id", "seq", name="uq_transcript_seq"),
    )


def downgrade() -> None:
    # Live transcripts are interview evidence. Refuse to drop them (or room state) unless the operator has stopped the
    # live agent, let open rooms close, taken a backup and opted in; see docs/live-interviews.md (Rollback).
    import os

    checks = {
        "live transcript segment(s)": "SELECT count(*) FROM interview_transcript_segments",
        "live interview room(s)": "SELECT count(*) FROM live_interview_rooms",
        "live-format interview version(s)": "SELECT count(*) FROM interview_versions WHERE format = 'live'",
        "interview session(s) with a chosen live/written mode": "SELECT count(*) FROM interview_sessions WHERE mode IS NOT NULL",
    }
    bind = op.get_bind()
    found = [f"{n} {label}" for label, q in checks.items() if (n := bind.execute(sa.text(q)).scalar())]
    if found and os.environ.get("APTURA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(f"This downgrade would delete {', '.join(found)}. Stop the live agent, wait until no room is "
                           "open, back up the database, then rerun with APTURA_ALLOW_DESTRUCTIVE_DOWNGRADE=1.")
    op.drop_table("interview_transcript_segments")
    op.drop_table("live_agent_heartbeats")
    op.drop_table("live_interview_rooms")
    op.drop_column("interview_sessions", "mode")
    op.drop_column("interview_versions", "interviewer_instructions")
    op.drop_column("interview_versions", "max_questions")
    op.drop_column("interview_versions", "format")
