"""Prepare a rollback to a pre-PR 6 API: delete the ops notifications that the scoped inbox hides from their own
recipient.

A pre-PR 6 API reads every notification addressed to the caller; it knows nothing of project assignments
(0013), quarantined legacy rows (0015/0016) or platform alert audiences (0017). Serving ops traffic through it again
would show an ops user alerts they lost access to. This is step 3 of the rollback procedure in docs/PROJECT_SCOPE.md
("Upgrades and rollbacks"): prepare an unmuted admin with the ops role, stop every PR 6 API and worker, run this
while the ops roles still exist (it finds ops recipients by role), then make ops admin-only (the old API also broadcasts new project events to every ops user,
which no cleanup can prevent), then switch traffic:

    python -m app.tools.prepare_rollback                              # counts only
    python -m app.tools.prepare_rollback --apply                      # deletes them
    python -m app.tools.prepare_rollback --staff-alerts --apply       # also every staff alert of non-admin ops users

--staff-alerts is for a rollback that demotes non-admin ops users: the old API shows anyone their own notifications,
so a demoted user could still read the staff alerts they kept. It also deletes those (back-office links, platform
audiences, quarantined rows); their personal (expert-facing) notifications are kept.

It also lists and releases open staffing offers the old API can't settle correctly: offers beyond what their request
still needs (each request keeps its oldest offers up to the remaining minutes; the old API would let every one be
accepted), and offers whose project asks a staffing declaration the expert hasn't made (the old API can't take it
with the answer, so they could only expire). Ops make fresh offers once the upgraded API is back.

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
    staff_alert = or_(n.link.like("/ops/%"), n.required_permission.is_not(None))
    return and_(not_(is_admin), or_(
        and_(is_ops, or_(
            and_(n.scope_unresolved.is_(True), n.link.like("/ops/%")),  # personal alerts are kept (notifications._visible)
            and_(n.required_permission.is_not(None), not_(holds)),
            and_(n.project_id.is_not(None), not_(assigned)),
            false())),
        # A former ops user (role removed before this ran): the scoped inbox hides every staff alert from someone
        # without a staff role, but the old API would show it to them. Their personal alerts are kept.
        and_(not_(is_ops), staff_alert)))


def staff_alerts_clause():
    """Every staff alert addressed to a non-admin user, ops or former ops (what they lose when demoted)."""
    n = Notification
    is_admin = exists().where(UserRole.user_id == n.user_id, UserRole.role == "admin")
    return and_(not_(is_admin), or_(n.link.like("/ops/%"), n.required_permission.is_not(None)))


def _clause(staff_alerts: bool):
    return or_(hidden_clause(), staff_alerts_clause()) if staff_alerts else hidden_clause()


def count_hidden(db: Session, staff_alerts: bool = False) -> int:
    return db.scalar(select(func.count()).select_from(Notification).where(_clause(staff_alerts))) or 0


def purge_hidden(db: Session, staff_alerts: bool = False) -> int:
    res = db.execute(delete(Notification).where(_clause(staff_alerts)).execution_options(synchronize_session=False))
    return res.rowcount or 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="delete them (default: count only)")
    parser.add_argument("--staff-alerts", action="store_true",
                        help="also every staff alert of non-admin ops users (they are being demoted)")
    args = parser.parse_args(argv)
    what = "ops notifications" + (" (hidden, or staff alerts of non-admin ops users)" if args.staff_alerts
                                  else " hidden from their recipient")
    from app.modules.workforce import staffing

    with SessionLocal() as db:
        if not args.apply:
            print(f"{count_hidden(db, args.staff_alerts)} {what}; --apply deletes them")
            unfit = staffing.unfit_offers(db)
            print(f"{len(unfit)} open staffing offers the old API can't settle correctly; --apply releases them")
            for res, why in unfit:
                print(f"  offer {res.id} (request {res.staffing_request_id}, expert {res.expert_id}): {why}")
            return 0
        n = purge_hidden(db, args.staff_alerts)
        released = staffing.release_unfit_offers(db)
        db.commit()
    print(f"Deleted {n} {what}")
    print(f"Released {released} open staffing offers the old API can't settle correctly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
