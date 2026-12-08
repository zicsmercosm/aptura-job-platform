"""Platform-level ops notifications keep the permission their audience needed (PR 6, CodeRabbit round 14).

notify_ops with no project goes to the holders of a platform permission (e.g. compliance.manage for custom policy
requests). The permission is now stored with each such notification and rechecked when the inbox is read, so a former
holder who is still an ops user stops seeing alerts already delivered (they name projects or experts).

The upgrade backfills every platform-level ops alert from its kind (round 15): each notify_ops kind is sent with one
fixed permission (PLATFORM_AUDIENCE below; tests/test_pr6_round15.py keeps it in step with the code). Only ops alerts
are touched: every notify_ops alert links into the back-office (`/ops/...`, checked by tests/test_pr6_round18.py), so
experts' own notifications that share a kind name (application_review, linking to /expert/...) keep no audience.
Quarantined rows (0015/0016) are left alone. The condition doesn't depend on the recipient's current roles (round 18),
so a re-upgrade while ops roles are temporarily removed (the rollback procedure) still labels their alerts. Because
the audience is a function of the kind, a downgrade followed by a re-upgrade restores every label the downgrade
dropped. Pre-0013 rows are quarantined admins-only by 0015 already.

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


# The platform permission each notify_ops kind is sent with when it has no project (notify_ops defaults to
# talent.manage; staffing_interest_<status> kinds are matched by prefix).
PLATFORM_AUDIENCE: dict[str, str] = {
    "policy_request": "compliance.manage",
    "pilot_feedback": "library.manage",
    **{k: "talent.manage" for k in (
        "application_new", "application_review", "attempt_review", "availability_review", "identity_review",
        "integrity_response", "interview_submitted", "invite_response", "membership_ready", "msa_signed",
        "offer_response", "policy_request_reviewed", "project_policy_published", "proposal_submitted",
        "staffing_offer_accepted", "staffing_offer_declined", "staffing_offer_released", "support_request")},
}
PREFIX_AUDIENCE: dict[str, str] = {"staffing_interest_": "talent.manage"}


def _backfill() -> None:
    staff = ("n.project_id IS NULL AND n.required_permission IS NULL AND n.scope_unresolved = false "
             "AND n.link LIKE '/ops/%'")
    for kind, perm in PLATFORM_AUDIENCE.items():
        op.execute(sa.text(f"UPDATE notifications n SET required_permission = :p WHERE n.kind = :k AND {staff}")
                   .bindparams(p=perm, k=kind))
    for prefix, perm in PREFIX_AUDIENCE.items():
        op.execute(sa.text(f"UPDATE notifications n SET required_permission = :p WHERE n.kind LIKE :k AND {staff}")
                   .bindparams(p=perm, k=prefix + "%"))


def upgrade() -> None:
    op.add_column("notifications", sa.Column("required_permission", sa.String(64), nullable=True))
    _backfill()


def downgrade() -> None:
    op.drop_column("notifications", "required_permission")
