"""Task-based projects (PR 6).

* projects.pay_basis ('hour' or 'task', existing projects stay hourly) and projects.min_minutes_per_task /
  max_minutes_per_task, the range ops set for how long one task takes. It turns capacity (always minutes) into a range
  of expected tasks and earnings; demand given in tasks is planned at the maximum.
* staffing_requests.tasks: demand given in tasks on a task-based project (minutes stay the ledger's unit).
* staffing_interests.min_/max_minutes_per_task: the range snapshotted with the expert's answer.

Additive and reversible.

Revision ID: 0014
Revises: 0013
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: Union[str, Sequence[str], None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("pay_basis", sa.String(8), nullable=False, server_default="hour"))
    op.add_column("projects", sa.Column("min_minutes_per_task", sa.Integer(), nullable=True))
    op.add_column("projects", sa.Column("max_minutes_per_task", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_projects_pay_basis", "projects", "pay_basis IN ('hour', 'task')")
    op.create_check_constraint(
        "ck_projects_minutes_per_task", "projects",
        "(min_minutes_per_task IS NULL AND max_minutes_per_task IS NULL) OR "
        "(min_minutes_per_task BETWEEN 1 AND 480 AND max_minutes_per_task BETWEEN min_minutes_per_task AND 480)")
    op.add_column("staffing_requests", sa.Column("tasks", sa.Integer(), nullable=True))
    op.add_column("staffing_interests", sa.Column("min_minutes_per_task", sa.Integer(), nullable=True))
    op.add_column("staffing_interests", sa.Column("max_minutes_per_task", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("staffing_interests", "max_minutes_per_task")
    op.drop_column("staffing_interests", "min_minutes_per_task")
    op.drop_column("staffing_requests", "tasks")
    op.drop_constraint("ck_projects_minutes_per_task", "projects", type_="check")
    op.drop_constraint("ck_projects_pay_basis", "projects", type_="check")
    op.drop_column("projects", "max_minutes_per_task")
    op.drop_column("projects", "min_minutes_per_task")
    op.drop_column("projects", "pay_basis")
