"""PR 6, CodeRabbit round 17: before ops traffic goes back to a pre-PR 6 API (which can't enforce scope), the
rollback tool removes exactly the notifications the scoped inbox hides from their own recipient."""
import uuid

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.modules.access.models import OpsPermission
from app.modules.notifications.models import Notification
from app.modules.notifications.service import notify
from app.tools import prepare_rollback
from tests.test_project_scope import login, user_id, world  # noqa: F401  (fixture)

API = "/api/v1"


def _inbox(email: str) -> set[str]:
    return {n["title"] for n in login(email).ok("GET", f"{API}/me/notifications?limit=200")["items"]}


def _titles(uid: uuid.UUID) -> set[str]:
    with SessionLocal() as db:
        return set(db.scalars(select(Notification.title).where(Notification.user_id == uid)))


def test_rollback_tool_removes_only_what_the_scoped_inbox_hides(world, capsys):  # noqa: F811
    a, b = uuid.UUID(world["A"]["id"]), uuid.UUID(world["B"]["id"])
    ua = uuid.UUID(user_id("a@ops.dev"))  # assigned to A only
    admin = uuid.UUID(user_id("admin@test.dev"))
    expert = uuid.UUID(user_id("mb@test.dev"))
    with SessionLocal() as db:
        db.add(OpsPermission(user_id=ua, permission="library.manage", granted_at=clock.now()))
        notify(db, ua, "invite_response", "R17 Atlas visible", project_id=a)
        notify(db, ua, "invite_response", "R17 Borealis hidden", project_id=b)
        notify(db, ua, "pilot_feedback", "R17 library visible", required_permission="library.manage")
        notify(db, ua, "identity_review", "R17 talent hidden", required_permission="talent.manage")
        notify(db, ua, "assigned", "R17 personal visible")
        # A legacy staff alert of unknown project (every ops alert carries a back-office link; round 24).
        db.add(Notification(user_id=ua, kind="legacy", title="R17 quarantined hidden", body="", link="/ops/jobs/legacy",
                            scope_unresolved=True))
        notify(db, admin, "invite_response", "R17 admin Borealis", project_id=b)
        db.add(Notification(user_id=admin, kind="legacy", title="R17 admin quarantined", body="", scope_unresolved=True))
        notify(db, expert, "offer", "R17 expert own")
        db.commit()
    before = _inbox("a@ops.dev")
    assert {t for t in before if t.startswith("R17")} == {"R17 Atlas visible", "R17 library visible", "R17 personal visible"}

    with SessionLocal() as db:
        hidden = prepare_rollback.count_hidden(db)
    assert hidden >= 3
    assert prepare_rollback.main([]) == 0  # counts only, deletes nothing
    assert f"{hidden} ops notifications hidden from their recipient" in capsys.readouterr().out
    assert "R17 Borealis hidden" in _titles(ua)

    assert prepare_rollback.main(["--apply"]) == 0
    left = {t for t in _titles(ua) if t.startswith("R17")}
    assert left == {"R17 Atlas visible", "R17 library visible", "R17 personal visible"}
    assert {"R17 admin Borealis", "R17 admin quarantined"} <= _titles(admin)
    assert "R17 expert own" in _titles(expert)
    assert _inbox("a@ops.dev") == before  # nothing the user could read was removed
    with SessionLocal() as db:
        assert prepare_rollback.count_hidden(db) == 0
