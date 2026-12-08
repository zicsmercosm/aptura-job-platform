"""PR 6, CodeRabbit round 22: an application decision checks the job's project under the job-row lock (a concurrent
move to another project can't let the old project's ops decide), and migration 0015 attributes a legacy job alert to
the job's project only when the job was not edited after the alert was sent."""
import threading
import time
import uuid

from alembic import command
from sqlalchemy import select, text

from app.core.db import SessionLocal, engine
from app.modules.applications.models import Application
from app.modules.jobs.models import Job
from app.modules.notifications.models import Notification
from tests.test_pr6_round15 import _cfg
from tests.test_project_scope import login, make_ops, user_id, world  # noqa: F401  (fixture)

API = "/api/v1"


def test_a_job_moved_away_meanwhile_blocks_the_old_projects_decision(world):  # noqa: F811
    from tests.conftest import make_expert
    from tests.test_journey import profile_body, setup_job

    a, b, admin = world["A"], world["B"], world["admin"]
    _quiz, job = setup_job(admin, evergreen=False, project_id=a["id"])
    e = make_expert("r22cand@test.dev", "R22 Candidate")
    e.ok("PUT", f"{API}/me/profile", json=profile_body(name="R22 Candidate", phone="+44 7700 922222"))
    app = e.ok("POST", f"{API}/jobs/{job['id']}/apply", 201, json={})
    ops_a = login("a@ops.dev")  # manages A only
    result = {}

    with SessionLocal() as other:  # another editor holds the job lock and moves the job to B
        other.execute(select(Job.id).where(Job.id == uuid.UUID(job["id"])).with_for_update())
        other.execute(text("UPDATE jobs SET project_id = :p WHERE id = :j"), {"p": uuid.UUID(b["id"]), "j": uuid.UUID(job["id"])})

        def decide():
            result["r"] = ops_a.c.request("POST", f"{API}/ops/applications/{app['id']}/decision",
                                          json={"decision": "reject", "reason": "R22 not a fit"})

        t = threading.Thread(target=decide)
        t.start()
        time.sleep(0.8)  # the decision now waits for the job lock (or, unfixed, has already passed its check)
        other.commit()
    t.join(10)
    assert result["r"].status_code == 404, result["r"].text
    with SessionLocal() as db:
        assert db.get(Application, uuid.UUID(app["id"])).status != "rejected"
        assert not db.scalar(select(Notification.id).where(Notification.body.like("%R22 not a fit%")))


def test_0015_quarantines_job_alerts_sent_before_the_job_was_edited():
    from tests.test_project_scope import admin_api

    admin = admin_api()
    p = admin.ok("POST", f"{API}/ops/projects", 201, json={"name": "R22 Destination", "capacity": 3})
    job = admin.ok("POST", f"{API}/ops/jobs", 201, json={"job_type": "project", "title": "R22 job", "project_id": p["id"],
                                                         "description": "Annotate tasks for the project team carefully.",
                                                         "skills": ["Python"]})
    make_ops("r22@ops.dev", "R22 Ops")
    uid = uuid.UUID(user_id("r22@ops.dev"))
    jid = uuid.UUID(job["id"])
    cfg = _cfg()
    command.downgrade(cfg, "0014")
    try:
        with engine.begin() as conn:
            ins = text("INSERT INTO notifications (id, user_id, kind, title, body, link, created_at, updated_at) "
                       "VALUES (:id, :u, 'application', :t, '', :l, :c, :c)")
            # Sent before an edit (the old API may have moved the job since): origin unknown.
            conn.execute(ins, {"id": uuid.uuid4(), "u": uid, "t": "R22 before edit", "l": f"/ops/jobs/{jid}",
                               "c": "2026-01-01T09:00:00+00"})
            conn.execute(text("INSERT INTO audit_events (id, actor_id, entity_type, entity_id, action, meta, created_at, updated_at) "
                              "VALUES (:id, NULL, 'job', :j, 'job_updated', '{}', '2026-01-02T09:00:00+00', '2026-01-02T09:00:00+00')"),
                         {"id": uuid.uuid4(), "j": jid})
            # Sent after the last edit: the job's project is the one it was sent for.
            conn.execute(ins, {"id": uuid.uuid4(), "u": uid, "t": "R22 after edit", "l": f"/ops/jobs/{jid}",
                               "c": "2026-01-03T09:00:00+00"})
    finally:
        command.upgrade(cfg, "head")
    with SessionLocal() as db:
        rows = {n.title: n for n in db.scalars(select(Notification).where(Notification.title.like("R22 %edit")))}
        assert rows["R22 before edit"].project_id is None and rows["R22 before edit"].scope_unresolved is True
        assert str(rows["R22 after edit"].project_id) == p["id"] and rows["R22 after edit"].scope_unresolved is False
