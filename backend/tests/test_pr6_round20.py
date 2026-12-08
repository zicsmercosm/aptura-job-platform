"""PR 6, CodeRabbit round 20: staff alerts stay restricted when the recipient's ops role is removed (the inbox no
longer falls back to "personal" for them), and migration 0015 quarantines unresolved back-office alerts whatever the
recipient's roles are at upgrade time."""
import uuid

from alembic import command
from sqlalchemy import delete, select, text

from app.core.db import SessionLocal, engine
from app.modules.auth.models import UserRole
from app.modules.notifications.models import Notification
from app.modules.notifications.service import notify
from tests.test_pr6_round15 import _cfg
from tests.test_project_scope import login, make_ops, user_id, world  # noqa: F401  (fixture)

API = "/api/v1"


def _inbox(email: str) -> set[str]:
    return {n["title"] for n in login(email).ok("GET", f"{API}/me/notifications?limit=200")["items"]}


def _demote(uid: uuid.UUID) -> None:
    with SessionLocal() as db:
        db.execute(delete(UserRole).where(UserRole.user_id == uid, UserRole.role == "ops"))
        db.commit()


def test_removing_the_ops_role_hides_staff_alerts_but_keeps_personal_ones(world):  # noqa: F811
    ua = uuid.UUID(user_id("a@ops.dev"))
    b = uuid.UUID(world["B"]["id"])
    with SessionLocal() as db:
        notify(db, ua, "invite_response", "R20 project alert", link=f"/ops/projects/{b}", project_id=b)
        notify(db, ua, "policy_request", "R20 platform alert", link="/ops/compliance", required_permission="compliance.manage")
        notify(db, ua, "msa_signed", "R20 unlabelled staff alert", link="/ops/experts/x")
        db.add(Notification(user_id=ua, kind="legacy", title="R20 quarantined", body="", scope_unresolved=True))
        notify(db, ua, "profile_refresh", "R20 personal", link="/expert/profile")
        db.commit()
    _demote(ua)
    titles = {t for t in _inbox("a@ops.dev") if t.startswith("R20")}
    assert titles == {"R20 personal"}
    # The unread badge agrees with the list.
    r = login("a@ops.dev").ok("GET", f"{API}/me/notifications?limit=200")
    assert r["unread"] == sum(1 for n in r["items"] if not n.get("read_at"))


def test_experts_still_see_their_own_notifications(world):  # noqa: F811
    eid = uuid.UUID(user_id("mb@test.dev"))
    with SessionLocal() as db:
        notify(db, eid, "offer", "R20 expert offer", link="/expert/offers")
        notify(db, eid, "assigned", "R20 expert no link")
        db.commit()
    assert {"R20 expert offer", "R20 expert no link"} <= _inbox("mb@test.dev")


def test_0015_quarantines_back_office_alerts_of_a_demoted_recipient():
    make_ops("r20@ops.dev", "Demoted During Rollback")
    uid = uuid.UUID(user_id("r20@ops.dev"))
    cfg = _cfg()
    command.downgrade(cfg, "0014")
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM user_roles WHERE user_id = :u AND role = 'ops'"), {"u": uid})
            conn.execute(text("INSERT INTO notifications (id, user_id, kind, title, body, link, created_at, updated_at) "
                              "VALUES (:id, :u, 'project_policy_published', 'R20 lost project', '', '/ops/compliance', "
                              "now(), now())"), {"id": uuid.uuid4(), "u": uid})
    finally:
        command.upgrade(cfg, "head")
    with SessionLocal() as db:
        n = db.scalar(select(Notification).where(Notification.user_id == uid, Notification.title == "R20 lost project"))
        assert n.scope_unresolved is True and n.required_permission is None
        db.add(UserRole(user_id=uid, role="ops"))  # access restored after the re-upgrade
        db.commit()
    assert "R20 lost project" not in _inbox("r20@ops.dev")
