"""Platform-level ops notifications keep the permission their audience needed (PR 6, CodeRabbit round 14).

notify_ops with no project goes to the holders of a platform permission (e.g. compliance.manage for custom policy
requests). The permission is now stored with each such notification and rechecked when the inbox is read, so a former
holder who is still an ops user stops seeing alerts already delivered (they name projects). Existing custom policy
request alerts are backfilled; other legacy rows have no stored audience and stay as they were.

Additive and reversible: the downgrade drops the column.

Revision ID: 0017
Revises: 0016
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: Union[str, Sequence[str], None] = "0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("notifications", sa.Column("required_permission", sa.String(64), nullable=True))
    op.execute("UPDATE notifications SET required_permission = 'compliance.manage' "
               "WHERE kind = 'policy_request' AND project_id IS NULL")


def downgrade() -> None:
    op.drop_column("notifications", "required_permission")
