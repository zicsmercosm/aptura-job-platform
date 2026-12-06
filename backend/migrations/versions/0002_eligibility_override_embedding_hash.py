"""Assignment eligibility overrides and project embedding freshness.

Additive and reversible: two nullable columns, no data rewritten. Existing project embeddings have no content hash,
so matching treats them as stale until they are recomputed (`python -m app.tools.reembed`).

Revision ID: 0002
Revises: 0001
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("embedding_content_hash", sa.String(length=64), nullable=True))
    op.add_column("project_memberships", sa.Column("eligibility_override", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("project_memberships", "eligibility_override")
    op.drop_column("projects", "embedding_content_hash")
