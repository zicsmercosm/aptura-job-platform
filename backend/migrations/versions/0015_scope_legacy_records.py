"""Scope records written before project scoping (PR 6, CodeRabbit round 1).

* notifications.scope_unresolved: before 0013, project events were sent to every ops user with no project id. Rows
  whose project can be read from their link (/ops/projects/<id>, /ops/jobs/<id>) get that project; the remaining
  pre-0013 ops notifications are marked unresolved and shown to admins only, instead of being treated as platform-level
  (which would show another project's details to an ops user assigned elsewhere). Experts' own notifications (links
  under /expert, or recipients without an ops role) are untouched. A back-office link (/ops/...) marks an ops alert
  whatever the recipient's roles are now (round 20), so an ops user whose role is removed during a rollback and
  restored after a re-upgrade still gets their unresolved alerts quarantined.
  A job link is attributed only when the job was never edited (rounds 22-23): the old API could move a job to another
  project, the alert carries no record of the project it was sent for, and timestamps (transaction start times) can't
  order an edit against an alert, so an alert on any job with a job_updated audit event stays unresolved (admins only)
  rather than going to the job's current project.
* audit_events.project_id backfilled for support requests and job invitations (the 0013 backfill missed them).

Additive and reversible: the downgrade drops the flag; backfilled project ids are left in place (they are facts).

Revision ID: 0015
Revises: 0014
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: Union[str, Sequence[str], None] = "0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID_RE = "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


def upgrade() -> None:
    op.add_column("notifications", sa.Column("scope_unresolved", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute(f"""
        UPDATE notifications n SET project_id = p.id FROM projects p
        WHERE n.project_id IS NULL AND n.link ~ '^/ops/projects/{UUID_RE}'
          AND p.id = substring(n.link from '^/ops/projects/({UUID_RE})')::uuid""")
    op.execute(f"""
        UPDATE notifications n SET project_id = j.project_id FROM jobs j
        WHERE n.project_id IS NULL AND j.project_id IS NOT NULL AND n.link ~ '^/ops/jobs/{UUID_RE}'
          AND j.id = substring(n.link from '^/ops/jobs/({UUID_RE})')::uuid
          AND NOT EXISTS (SELECT 1 FROM audit_events a WHERE a.entity_type = 'job' AND a.entity_id = j.id
                          AND a.action = 'job_updated')""")
    op.execute("""
        UPDATE notifications n SET scope_unresolved = true
        WHERE n.project_id IS NULL AND (n.link IS NULL OR n.link NOT LIKE '/expert%')
          AND (n.link LIKE '/ops/%'
               OR EXISTS (SELECT 1 FROM user_roles r WHERE r.user_id = n.user_id AND r.role IN ('ops', 'admin')))""")
    op.execute("""
        UPDATE audit_events a SET project_id = s.project_id FROM support_requests s
        WHERE a.project_id IS NULL AND a.entity_type = 'support_request' AND a.entity_id = s.id AND s.project_id IS NOT NULL""")
    op.execute("""
        UPDATE audit_events a SET project_id = j.project_id FROM job_invitations i JOIN jobs j ON j.id = i.job_id
        WHERE a.project_id IS NULL AND a.entity_type = 'job_invitation' AND a.entity_id = i.id AND j.project_id IS NOT NULL""")


def downgrade() -> None:
    op.drop_column("notifications", "scope_unresolved")
