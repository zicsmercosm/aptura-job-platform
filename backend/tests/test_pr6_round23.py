"""PR 6, CodeRabbit round 23: interview invitations, application-linked requirement withdrawals and offer writes
check the job's project under the job-row lock (as application decisions do), so a concurrent move of the job to a
project the operator doesn't manage leaves them with a 404 and nothing written."""
import threading
import uuid

import pytest
from sqlalchemy import func, select, text

from app.core.db import SessionLocal
from app.modules.interviews.models import InterviewRequirement, InterviewSession
from app.modules.jobs.models import Job
from app.modules.onboarding.models import Offer
from tests.test_pr6_round22 import wait_for_lock_waiter
from tests.test_project_scope import login, world  # noqa: F401  (fixture)

API = "/api/v1"


def _application(world, email: str):  # noqa: F811
    from tests.conftest import make_expert
    from tests.test_journey import profile_body, setup_job

    _quiz, job = setup_job(world["admin"], evergreen=False, project_id=world["A"]["id"])
    e = make_expert(email, "R23 Candidate")
    e.ok("PUT", f"{API}/me/profile", json=profile_body(name="R23 Candidate", phone="+44 7700 923" + str(abs(hash(email)) % 1000).zfill(3)))
    app = e.ok("POST", f"{API}/jobs/{job['id']}/apply", 201, json={})
    eid = e.ok("GET", f"{API}/auth/me")["expert_id"]
    return job, app, eid


def _while_moved_to_b(world, job_id: str, call):  # noqa: F811
    """Hold the job lock, move the job to B, start the request, wait until it blocks on the lock, then commit."""
    result = {}
    with SessionLocal() as other:
        other.execute(select(Job.id).where(Job.id == uuid.UUID(job_id)).with_for_update())
        other.execute(text("UPDATE jobs SET project_id = :p WHERE id = :j"),
                      {"p": uuid.UUID(world["B"]["id"]), "j": uuid.UUID(job_id)})
        t = threading.Thread(target=lambda: result.setdefault("r", call()))
        t.start()
        wait_for_lock_waiter()
        other.commit()
    t.join(10)
    return result["r"]


def _count(model, **where):
    with SessionLocal() as db:
        q = select(func.count()).select_from(model)
        for k, v in where.items():
            q = q.where(getattr(model, k) == v)
        return db.scalar(q)


def test_interview_invite_waits_for_a_job_move(world):  # noqa: F811
    from tests.test_interviews import TEMPLATE

    job, app, eid = _application(world, "r23iv@test.dev")
    t = world["admin"].ok("POST", f"{API}/ops/interview-templates", 201, json=TEMPLATE)
    ops_a = login("a@ops.dev")
    r = _while_moved_to_b(world, job["id"], lambda: ops_a.c.request("POST", f"{API}/ops/interviews", json={
        "template_id": t["id"], "expert_id": eid, "application_id": app["id"]}))
    assert r.status_code == 404, r.text
    assert _count(InterviewSession, application_id=uuid.UUID(app["id"])) == 0


def test_requirement_withdrawal_waits_for_a_job_move(world):  # noqa: F811
    from tests.test_interview_library import publish_interview

    job, app, _eid = _application(world, "r23req@test.dev")
    v = publish_interview(world["admin"], name="R23 interview")
    with SessionLocal() as db:
        req = InterviewRequirement(application_id=uuid.UUID(app["id"]), version_id=uuid.UUID(v["id"]),
                                   added_by_transition=True)
        db.add(req)
        db.commit()
        rid = req.id
    ops_a = login("a@ops.dev")
    r = _while_moved_to_b(world, job["id"], lambda: ops_a.c.request(
        "POST", f"{API}/ops/interview-requirements/{rid}/withdraw", json={"reason": "R23 no longer needed here"}))
    assert r.status_code == 404, r.text
    with SessionLocal() as db:
        assert db.get(InterviewRequirement, rid).status == "pending"


@pytest.mark.parametrize("action", ["send", "withdraw"])
def test_offer_writes_wait_for_a_job_move(world, action):  # noqa: F811
    job, app, eid = _application(world, f"r23offer{action}@test.dev")
    with SessionLocal() as db:  # what an accepted application looks like, without the full assessment flow
        db.execute(text("UPDATE applications SET status = 'accepted' WHERE id = :a"), {"a": uuid.UUID(app["id"])})
        db.commit()
    ops_a = login("a@ops.dev")
    if action == "send":
        r = _while_moved_to_b(world, job["id"], lambda: ops_a.c.request("POST", f"{API}/ops/offers", json={
            "expert_id": eid, "application_id": app["id"], "rate": 40}))
        assert r.status_code == 404, r.text
        assert _count(Offer, application_id=uuid.UUID(app["id"])) == 0
    else:
        o = world["admin"].ok("POST", f"{API}/ops/offers", 201, json={"expert_id": eid, "application_id": app["id"], "rate": 40})
        r = _while_moved_to_b(world, job["id"], lambda: ops_a.c.request(
            "POST", f"{API}/ops/offers/{o['id']}/withdraw?reason=R23"))
        assert r.status_code == 404, r.text
        with SessionLocal() as db:
            assert db.get(Offer, uuid.UUID(o["id"])).status != "withdrawn"
