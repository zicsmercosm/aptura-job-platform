"""PR 6, CodeRabbit round 14: membership end and request close write the released offers before touching their
interests (one lock order: offers, then interests), and a platform alert's audience is rechecked when it's read."""
import uuid

from sqlalchemy import event, select

from app.core import clock
from app.core.db import SessionLocal, engine
from tests.test_pr6_round6 import _offered
from tests.test_project_scope import login, make_ops, user_id
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)

API = "/api/v1"


class _Statements:
    def __init__(self):
        self.seen: list[str] = []

    def __enter__(self):
        event.listen(engine, "before_cursor_execute", self._on)
        return self

    def __exit__(self, *exc):
        event.remove(engine, "before_cursor_execute", self._on)

    def _on(self, conn, cursor, statement, params, context, executemany):
        self.seen.append(" ".join(statement.split()))

    def first(self, *needles) -> int:
        return next(n for n, s in enumerate(self.seen) if all(x in s for x in needles))


def test_membership_end_writes_the_released_offer_before_probing_its_interest(ops):  # noqa: F811
    from app.modules.workforce.models import StaffingInterest
    from app.modules.workforce.service import release_membership
    from app.modules.projects.models import ProjectMembership

    _e, _r, o, _offer = _offered(ops, "r14-order-end@test.dev")
    with SessionLocal() as db:
        m = db.get(ProjectMembership, db.get(StaffingInterest, uuid.UUID(o["id"])).membership_id)
        with _Statements() as st:
            release_membership(db, m, "Left the project.")
        db.rollback()
    assert st.first("UPDATE allocation_reservations") < st.first("staffing_interests", "SKIP LOCKED")


def test_closing_a_request_writes_the_released_offers_before_its_interests(ops):  # noqa: F811
    from app.modules.auth.models import User
    from app.modules.workforce import interest, staffing
    from app.modules.workforce.models import StaffingRequest

    _e, r, _o, _offer = _offered(ops, "r14-order-close@test.dev")
    with SessionLocal() as db:
        actor = db.scalars(select(User)).first()
        with _Statements() as st:
            staffing.set_status(db, uuid.UUID(r["id"]), "closed", actor)
            interest.close_request(db, db.get(StaffingRequest, uuid.UUID(r["id"])))
            db.flush()
        db.rollback()
    assert st.first("UPDATE allocation_reservations") < st.first("FROM staffing_interests")


def test_a_platform_alert_is_hidden_once_its_permission_is_revoked(ops):  # noqa: F811
    from app.modules.access.models import OpsPermission
    from app.modules.notifications.service import notify_ops

    make_ops("r14-compliance@ops.dev", "Former Reviewer")
    uid = uuid.UUID(user_id("r14-compliance@ops.dev"))
    with SessionLocal() as db:
        db.add(OpsPermission(user_id=uid, permission="compliance.manage", granted_at=clock.now()))
        db.flush()
        notify_ops(db, "policy_request", "Custom policy request: Atlas rules", "Atlas", "/ops/compliance",
                   project_id=None, permission="compliance.manage")
        db.commit()
    titles = lambda: {n["title"] for n in login("r14-compliance@ops.dev").ok("GET", f"{API}/me/notifications")["items"]}  # noqa: E731
    assert "Custom policy request: Atlas rules" in titles()
    with SessionLocal() as db:
        db.scalar(select(OpsPermission).where(OpsPermission.user_id == uid)).revoked_at = clock.now()
        db.commit()
    assert "Custom policy request: Atlas rules" not in titles()
