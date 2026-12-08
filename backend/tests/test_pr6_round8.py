"""PR 6, CodeRabbit round 8: a notification written after migration 0015 by pre-scoping code (a worker or API still
running during a rolling deploy, which sets no project id and doesn't know scope_unresolved) is quarantined for
admins, never shown to every ops user as platform-level. Current code's writes are unaffected."""
import uuid

from sqlalchemy import text

from app.core.db import SessionLocal, engine
from app.modules.notifications import service as notifications
from tests.test_project_scope import login, user_id, world  # noqa: F401  (fixture)

API = "/api/v1"


def _old_writer(uid, title):
    with engine.begin() as conn:  # the pre-PR 6 insert: no project_id, no scope_unresolved
        conn.execute(text("INSERT INTO notifications (id, user_id, kind, title, body, link, created_at, updated_at) "
                          "VALUES (:id, :u, 'staffing_interest_withdrawn', :t, '', '/ops/capacity', now(), now())"),
                     {"id": uuid.uuid4(), "u": uid, "t": title})


def _titles(email):
    return {n["title"] for n in login(email).ok("GET", f"{API}/me/notifications")["items"]}


def test_a_legacy_writers_unattributed_notification_is_admins_only(world):  # noqa: F811
    _old_writer(uuid.UUID(user_id("a@ops.dev")), "Borealis: Member Bee withdrew interest")
    _old_writer(uuid.UUID(user_id("admin@test.dev")), "Borealis: Member Bee withdrew interest (admin)")
    assert "Borealis: Member Bee withdrew interest" not in _titles("a@ops.dev")
    assert "Borealis: Member Bee withdrew interest (admin)" in {
        n["title"] for n in world["admin"].ok("GET", f"{API}/me/notifications")["items"]}


def test_current_platform_level_notifications_still_reach_ops(world):  # noqa: F811
    with SessionLocal() as db:
        notifications.notify(db, uuid.UUID(user_id("a@ops.dev")), "platform", "Platform maintenance tonight")
        db.commit()
    assert "Platform maintenance tonight" in _titles("a@ops.dev")
