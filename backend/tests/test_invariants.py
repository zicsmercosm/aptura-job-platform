"""Regression tests for the PR #2 assessment invariants recorded in docs/INVARIANTS.md. Change these only together
with that document."""
from datetime import timedelta

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.modules.audit.models import AuditEvent
from tests.conftest import decl, make_expert
from tests.test_journey import QUIZ, profile_body

ONE_TRY = {**QUIZ, "version": {**QUIZ["version"], "max_attempts": 1}}


def _job(ops, version_id, title="Pool"):
    job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": title, "assessment_version_ids": [version_id]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
    return job


def _apply(expert, job, name="Ada Lovelace"):
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body(name))
    return expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})


def _relogin(*pairs):
    for client, email in pairs:
        client.ok("POST", "/api/v1/auth/login", json={"email": email, "password": "password123"})


def test_invariant_1_attempt_budget_is_per_expert_and_version(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=ONE_TRY)
    job = _job(ops, quiz["latest"]["id"])
    req = _apply(expert, job)["steps"][0]["requirement_id"]
    att = expert.ok("POST", f"/api/v1/assessment-requirements/{req}/start")
    expert.ok("POST", f"/api/v1/me/attempts/{att['id']}/submit", json={"answers": {"q1": "a", "q2": ["b"]}, "declarations": decl(expert, att["id"])})
    r = expert.post(f"/api/v1/assessment-requirements/{req}/start")
    assert r.status_code == 409 and r.json()["error"]["code"] in ("attempts_exhausted", "parent_closed")
    # A different job using the same version doesn't open a new budget either.
    sibling = expert.ok("POST", f"/api/v1/jobs/{_job(ops, quiz['latest']['id'], 'Pool B')['id']}/apply", 201, json={})
    r = expert.post(f"/api/v1/assessment-requirements/{sibling['steps'][0]['requirement_id']}/start")
    assert r.status_code == 409 and r.json()["error"]["code"] in ("attempts_exhausted", "parent_closed")

    # Another expert's budget on the same version is untouched.
    other = make_expert("grace@test.dev", "Grace Hopper")
    req2 = _apply(other, job, "Grace Hopper")["steps"][0]["requirement_id"]
    assert other.ok("POST", f"/api/v1/assessment-requirements/{req2}/start")["attempt_no"] == 1

    # A new published version has its own budget for the first expert.
    v2 = ops.ok("POST", f"/api/v1/ops/assessments/{quiz['id']}/versions", 201, json=ONE_TRY["version"])
    job2 = _job(ops, v2["latest"]["id"], "Pool v2")
    req3 = expert.ok("POST", f"/api/v1/jobs/{job2['id']}/apply", 201, json={})["steps"][0]["requirement_id"]
    assert expert.ok("POST", f"/api/v1/assessment-requirements/{req3}/start")["attempt_no"] == 1


def test_invariant_2_sibling_requirement_resumes_the_unresolved_attempt(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=ONE_TRY)
    a = _apply(expert, _job(ops, quiz["latest"]["id"], "Pool A"))
    b = expert.ok("POST", f"/api/v1/jobs/{_job(ops, quiz['latest']['id'], 'Pool B')['id']}/apply", 201, json={})
    att = expert.ok("POST", f"/api/v1/assessment-requirements/{a['steps'][0]['requirement_id']}/start")
    resumed = expert.ok("POST", f"/api/v1/assessment-requirements/{b['steps'][0]['requirement_id']}/start")
    assert resumed["id"] == att["id"] and resumed["attempt_no"] == 1  # no second attempt spent


def test_invariant_3_late_in_progress_attempt_is_submittable_and_lateness_recorded(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=ONE_TRY)  # 20-minute limit
    req = _apply(expert, _job(ops, quiz["latest"]["id"]))["steps"][0]["requirement_id"]
    att = expert.ok("POST", f"/api/v1/assessment-requirements/{req}/start")
    clock.set_now(clock.now() + timedelta(hours=3))
    _relogin((expert, "ada@test.dev"))
    expert.ok("PUT", f"/api/v1/me/attempts/{att['id']}/draft", json={"answers": {"q1": "b"}})  # drafts still save
    out = expert.ok("POST", f"/api/v1/me/attempts/{att['id']}/submit", json={"answers": {"q1": "b", "q2": ["a", "c"]}, "declarations": decl(expert, att["id"])})
    assert out["status"] == "passed"
    with SessionLocal() as db:
        ev = db.scalar(select(AuditEvent).where(AuditEvent.entity_id == att["id"], AuditEvent.action == "attempt_submitted"))
        assert ev.meta["late"] is True


def test_invariant_4_requirement_not_failed_while_final_attempt_is_late_but_in_progress(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=ONE_TRY)
    app = _apply(expert, _job(ops, quiz["latest"]["id"]))
    req = app["steps"][0]["requirement_id"]
    att = expert.ok("POST", f"/api/v1/assessment-requirements/{req}/start")  # the only attempt
    clock.set_now(clock.now() + timedelta(days=2))
    _relogin((expert, "ada@test.dev"), (ops, "ops@test.dev"))
    # Every path that re-evaluates the step leaves it pending: the application page, a new sibling application, and
    # starting again (which resumes).
    shown = expert.ok("GET", f"/api/v1/me/applications/{app['id']}")
    assert shown["steps"][0]["status"] == "pending" and shown["status"] != "rejected"
    sibling = expert.ok("POST", f"/api/v1/jobs/{_job(ops, quiz['latest']['id'], 'Pool C')['id']}/apply", 201, json={})
    assert sibling["steps"][0]["status"] == "pending"
    assert expert.ok("POST", f"/api/v1/assessment-requirements/{req}/start")["id"] == att["id"]
    expert.ok("POST", f"/api/v1/me/attempts/{att['id']}/submit", json={"answers": {"q1": "b", "q2": ["a", "c"]}, "declarations": decl(expert, att["id"])})
    assert expert.ok("GET", f"/api/v1/me/applications/{app['id']}")["steps"][0]["status"] == "satisfied"
