"""Quarantine notifications written by pre-PR 6 code after 0015 (PR 6, CodeRabbit round 8).

A worker or API from before project scoping that keeps running during a rolling deploy writes project notifications
with no project id and doesn't know scope_unresolved, so the column's server default decided what they meant: false
made them platform-level, visible to every ops user. The default is now true, so such a write is admins-only until
someone looks at it. Current code always sets the flag explicitly (false), so its writes are unaffected.

Additive and reversible: the downgrade restores the false default (rows already written keep their flag).

Revision ID: 0016
Revises: 0015
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: Union[str, Sequence[str], None] = "0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("notifications", "scope_unresolved", server_default=sa.true())


def downgrade() -> None:
    op.alter_column("notifications", "scope_unresolved", server_default=sa.false())
