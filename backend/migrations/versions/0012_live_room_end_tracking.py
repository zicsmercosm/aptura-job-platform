"""Live interview rooms: when an End was requested (so a fallback can finalise it) and whether the provider room was
deleted (so failed deletes are retried). A separate revision because databases already at 0011 never re-run it.
IF NOT EXISTS keeps it safe on databases where a pre-release 0011 already created the columns. Additive and reversible.

Revision ID: 0012
Revises: 0011
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0012"
down_revision: Union[str, Sequence[str], None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE live_interview_rooms ADD COLUMN IF NOT EXISTS end_requested_at TIMESTAMP WITH TIME ZONE")
    op.execute("ALTER TABLE live_interview_rooms ADD COLUMN IF NOT EXISTS provider_closed BOOLEAN NOT NULL DEFAULT false")


def downgrade() -> None:
    # Only bookkeeping columns: dropping them loses no transcript or result.
    op.execute("ALTER TABLE live_interview_rooms DROP COLUMN IF EXISTS provider_closed")
    op.execute("ALTER TABLE live_interview_rooms DROP COLUMN IF EXISTS end_requested_at")
