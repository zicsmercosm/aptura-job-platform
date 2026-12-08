"""PR 6, CodeRabbit round 21: experts keep alerts an older writer stored with the quarantine default; job edits and
status changes check the source project on the locked row; the rollback tool can drop demoted users' staff alerts."""
import threading
import time
import uuid

from sqlalchemy import select, text

from app.core.db import SessionLocal, engine
from app.modules.jobs.models import Job
from app.modules.notifications.models import Notification
from app.modules.notifications.service import notify
from app.tools import prepare_rollback
from tests.test_pr6_round22 import wait_for_lock_waiter
from tests.test_project_scope import login, user_id, world  # noqa: F401  (fixture)

API = "/api/v1"


def test_an_expert_alert_written_with_the_quarantine_default_stays_visible(world):  # noqa: F811
    eid = uuid.UUID(user_id("mb@test.dev"))
    with engine.begin() as conn:  # as an older writer does: scope_unresolved left to the column default (true)
        conn.execute(text("INSERT INTO notifications (id, user_id, kind, title, body, link, created_at, updated_at) "
                          "VALUES (:id, :u, 'offer', 'R21 old-writer offer', '', '/expert/onboarding', now(), now())"),
                     {"id": uuid.uuid4(), "u": eid})
        conn.execute(text("INSERT INTO notifications (id, user_id, kind, title, body, created_at, updated_at) "
                          "VALUES (:id, :u, 'assigned', 'R21 old-writer no link', '', now(), now())"),
                     {"id": uuid.uuid4(), "u": eid})
    with SessionLocal() as db:
        assert all(db.scalars(select(Notification.scope_unresolved).where(Notification.title.like("R21 old-writer%"))))
    r = login("mb@test.dev").ok("GET", f"{API}/me/notifications?limit=200")
    titles = {n["title"] for n in r["items"]}
    assert {"R21 old-writer offer", "R21 old-writer no link"} <= titles
    assert r["unread"] >= 2


def _job_body(project_id: str, title: str) -> dict:
    return {"job_type": "project", "title": title, "project_id": project_id,
            "description": "Annotate tasks for the project team carefully.", "skills": ["Python"]}


def test_a_job_moved_away_meanwhile_cant_be_edited_by_the_old_projects_ops(world):  # noqa: F811
    a, b = world["A"], world["B"]
    admin = world["admin"]
    job = admin.ok("POST", f"{API}/ops/jobs", 201, json=_job_body(a["id"], "R21 Atlas job"))
    ops_a = login("a@ops.dev")  # manages A only
    result = {}

    with SessionLocal() as other:  # another editor holds the job lock and moves it to B
        other.execute(select(Job.id).where(Job.id == uuid.UUID(job["id"])).with_for_update())
        other.execute(text("UPDATE jobs SET project_id = :p WHERE id = :j"), {"p": uuid.UUID(b["id"]), "j": uuid.UUID(job["id"])})

        def edit():
            result["r"] = ops_a.c.request("PUT", f"{API}/ops/jobs/{job['id']}", json=_job_body(a["id"], "R21 hijacked"))

        t = threading.Thread(target=edit)
        t.start()
        wait_for_lock_waiter()  # the edit is blocked on the job lock (unfixed: it never waits, and this fails)
        other.commit()
    t.join(10)
    assert result["r"].status_code == 404, result["r"].text
    with SessionLocal() as db:
        j = db.get(Job, uuid.UUID(job["id"]))
        assert str(j.project_id) == b["id"] and j.title == "R21 Atlas job"


def test_staff_alerts_option_drops_what_demoted_users_could_still_read(world):  # noqa: F811
    ua = uuid.UUID(user_id("a@ops.dev"))
    admin = uuid.UUID(user_id("admin@test.dev"))
    a = uuid.UUID(world["A"]["id"])
    with SessionLocal() as db:
        notify(db, ua, "invite_response", "R21 visible staff alert", link=f"/ops/projects/{a}", project_id=a)
        notify(db, ua, "profile_refresh", "R21 personal", link="/expert/profile")
        notify(db, admin, "invite_response", "R21 admin alert", link=f"/ops/projects/{a}", project_id=a)
        db.commit()
    assert prepare_rollback.main(["--apply"]) == 0
    with SessionLocal() as db:
        assert "R21 visible staff alert" in set(db.scalars(select(Notification.title).where(Notification.user_id == ua)))
    assert prepare_rollback.main(["--staff-alerts", "--apply"]) == 0
    with SessionLocal() as db:
        left = set(db.scalars(select(Notification.title).where(Notification.title.like("R21 %"))))
    assert left == {"R21 personal", "R21 admin alert"}
