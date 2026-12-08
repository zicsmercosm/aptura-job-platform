"""Prepare a rollback to a pre-PR 6 API: delete the ops notifications that the scoped inbox hides from their own
recipient.

A pre-PR 6 API reads every notification addressed to the caller; it knows nothing of project assignments
(0013), quarantined legacy rows (0015/0016) or platform alert audiences (0017). Serving ops traffic through it again
would show an ops user alerts they lost access to. This is step 2 of the rollback procedure in docs/PROJECT_SCOPE.md
("Upgrades and rollbacks"): stop every PR 6 API and worker, run this while the ops roles still exist (it finds ops
recipients by role), then make ops admin-only (the old API also broadcasts new project events to every ops user,
which no cleanup can prevent), then switch traffic:

    python -m app.tools.prepare_rollback            # counts only
    python -m app.tools.prepare_rollback --apply    # deletes them

Only rows the upgraded reader already hides from their recipient are removed: admins' and experts' notifications
are kept, and so is anything an ops user can still read. Deleted alerts don't come back if access is re-granted
later; the records they pointed to are unaffected."""
import argparse
import sys

from sqlalchemy import and_, delete, exists, false, func, not_, or_, select
from sqlalchemy.orm import Session

import app.core.models_registry  # noqa: F401
from app.core.db import SessionLocal
from app.modules.access.models import OpsPermission, OpsProjectAssignment
from app.modules.auth.models import UserRole
from app.modules.notifications.models import Notification


def hidden_clause():
    """Notifications the scoped inbox (notifications.router._visible, All view) hides from their own recipient."""
    n = Notification
    is_ops = exists().where(UserRole.user_id == n.user_id, UserRole.role == "ops")
    is_admin = exists().where(UserRole.user_id == n.user_id, UserRole.role == "admin")
    holds = exists().where(OpsPermission.user_id == n.user_id, OpsPermission.permission == n.required_permission,
                           OpsPermission.revoked_at.is_(None))
    assigned = exists().where(OpsProjectAssignment.user_id == n.user_id, OpsProjectAssignment.project_id == n.project_id,
                              OpsProjectAssignment.revoked_at.is_(None))
    return and_(is_ops, not_(is_admin), or_(
        n.scope_unresolved.is_(True),
        and_(n.required_permission.is_not(None), not_(holds)),
        and_(n.project_id.is_not(None), not_(assigned)),
        false()))


def count_hidden(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Notification).where(hidden_clause())) or 0


def purge_hidden(db: Session) -> int:
    res = db.execute(delete(Notification).where(hidden_clause()).execution_options(synchronize_session=False))
    return res.rowcount or 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="delete them (default: count only)")
    args = parser.parse_args(argv)
    with SessionLocal() as db:
        if not args.apply:
            print(f"{count_hidden(db)} ops notifications are hidden from their recipient; --apply deletes them")
            return 0
        n = purge_hidden(db)
        db.commit()
    print(f"Deleted {n} ops notifications hidden from their recipient")
    return 0


if __name__ == "__main__":
    sys.exit(main())
