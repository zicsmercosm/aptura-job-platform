"""Assignment-time guards, eligibility overrides, evidence checks and embedding freshness."""
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.core.security import hash_password
from app.modules.auth.models import User, UserRole
from app.modules.experts.cv import _norm, evidence_supported
from app.modules.projects.models import ProjectMembership
from tests.conftest import Api, drain, make_expert, decl, accept_invitation
from tests.test_journey import QUIZ, answer_quiz, profile_body


@pytest.fixture
def admin():
    with SessionLocal() as db:
        u = User(email="admin@test.dev", password_hash=hash_password("password123"), full_name="Ada Admin")
        u.roles += [UserRole(role="ops"), UserRole(role="admin")]
        db.add(u)
        db.commit()
    a = Api()
    a.ok("POST", "/api/v1/auth/login", json={"email": "admin@test.dev", "password": "password123"})
    return a


def onboarded(ops, email="grace@test.dev", name="Grace Hopper", **profile):
    e = make_expert(email, name)
    e.ok("PUT", "/api/v1/me/profile", json=profile_body(name=name, **profile))
    eid = e.ok("GET", "/api/v1/auth/me")["expert_id"]
    o = ops.ok("POST", "/api/v1/ops/offers", 201, json={"expert_id": eid})
    e.ok("POST", f"/api/v1/me/offers/{o['id']}/respond", json={"accept": True})
    idv = e.ok("POST", "/api/v1/me/identity", 201, files={"file": ("id.pdf", b"%PDF-1.4 " + eid.encode(), "application/pdf")})
    ops.ok("POST", f"/api/v1/ops/identity/{idv['id']}/review", json={"verify": True})
    t = e.ok("GET", "/api/v1/me/onboarding")["msa"]["template"]["id"]
    e.ok("POST", "/api/v1/me/contracts/sign", 201, json={"template_id": t, "typed_name": name, "consent": True})
    return e, eid


def invite_and_accept(ops, expert, eid, project_id):
    m = ops.ok("POST", f"/api/v1/ops/projects/{project_id}/invitations", 201, json={"expert_id": eid, "rate": 40})
    accept_invitation(expert, m['id'])
    return m


def codes(r) -> set[str]:
    return {b["code"] for b in r.json()["error"]["blocked_by"]}


def test_mandatory_skill_enforced_at_assignment_with_audited_admin_override(ops, admin):
    expert, eid = onboarded(ops, skills=[{"name": "SQL", "evidence": "SQL warehouses"}])
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json={"name": "Rust audit", "mandatory_skills": ["Rust"]})
    m = invite_and_accept(ops, expert, eid, p["id"])

    r = ops.post(f"/api/v1/ops/memberships/{m['id']}/assign")
    assert r.status_code == 409 and codes(r) == {"missing_mandatory_skill"}
    assert r.json()["error"]["blocked_by"][0]["overridable"] is True
    shown = ops.ok("GET", f"/api/v1/ops/projects/{p['id']}")["memberships"][0]["blockers"]
    assert [b["code"] for b in shown] == ["missing_mandatory_skill"]

    rust = ["Missing mandatory skill(s): Rust"]
    override = {"override": {"reason": "Client confirmed Rust is learnable on the job", "messages": rust}}
    r = ops.post(f"/api/v1/ops/memberships/{m['id']}/assign", json=override)
    assert r.status_code == 403 and r.json()["error"]["code"] == "override_forbidden"  # plain ops can't override
    r = admin.post(f"/api/v1/ops/memberships/{m['id']}/assign", json={"override": {"reason": "ok", "messages": rust}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "reason_required"
    r = admin.post(f"/api/v1/ops/memberships/{m['id']}/assign", json={"override": {"reason": "A long enough reason", "messages": ["Missing mandatory skill(s): Go"]}})
    assert r.status_code == 409 and r.json()["error"]["code"] == "override_mismatch"

    done = admin.ok("POST", f"/api/v1/ops/memberships/{m['id']}/assign", json=override)
    assert done["status"] == "assigned"
    assert done["eligibility_override"]["codes"] == ["missing_mandatory_skill"]
    assert done["eligibility_override"]["reason"] == "Client confirmed Rust is learnable on the job"
    timeline = ops.ok("GET", f"/api/v1/ops/experts/{eid}")["timeline"]
    assert any(e["action"] == "eligibility_override" and "Rust" in (e["reason"] or "") for e in timeline)


def test_non_eligibility_blockers_cannot_be_overridden(ops, admin):
    expert = make_expert("new@test.dev", "New Person")
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body(name="New Person"))
    eid = expert.ok("GET", "/api/v1/auth/me")["expert_id"]
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json={"name": "Needs onboarding"})
    m = invite_and_accept(ops, expert, eid, p["id"])
    r = admin.post(f"/api/v1/ops/memberships/{m['id']}/assign",
                   json={"override": {"reason": "Trying to skip onboarding", "messages": ["Offer not accepted"]}})
    assert r.status_code == 409 and "offer_not_accepted" in codes(r)


def test_eligibility_rechecked_against_current_profile(ops):
    expert, eid = onboarded(ops)
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json={"name": "Python work", "mandatory_skills": ["Python"]})
    m = invite_and_accept(ops, expert, eid, p["id"])
    # Eligible at invite time; the expert then edits their profile and drops the skill.
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body(name="Grace Hopper", skills=[{"name": "SQL", "evidence": "SQL warehouses"}]))
    r = ops.post(f"/api/v1/ops/memberships/{m['id']}/assign")
    assert r.status_code == 409 and codes(r) == {"missing_mandatory_skill"}


def test_unknown_experience_is_not_treated_as_eligible(ops):
    expert, eid = onboarded(ops, years_experience=None)
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json={"name": "Senior review", "min_years_experience": 5})
    drain()
    row = next(r for r in ops.ok("GET", f"/api/v1/ops/projects/{p['id']}/matches")["results"] if r["expert_id"] == eid)
    assert row["eligibility"] == "unknown" and row["eligible"] is False
    m = invite_and_accept(ops, expert, eid, p["id"])
    r = ops.post(f"/api/v1/ops/memberships/{m['id']}/assign")
    assert r.status_code == 409 and codes(r) == {"experience_unverified"}

    expert.ok("PUT", "/api/v1/me/profile", json=profile_body(name="Grace Hopper", years_experience=3))
    r = ops.post(f"/api/v1/ops/memberships/{m['id']}/assign")
    assert codes(r) == {"insufficient_experience"}

    expert.ok("PUT", "/api/v1/me/profile", json=profile_body(name="Grace Hopper", years_experience=6))
    assert ops.ok("POST", f"/api/v1/ops/memberships/{m['id']}/assign")["status"] == "assigned"


def test_ranking_orders_eligible_then_unknown_then_ineligible(ops):
    for i, (name, years, skills) in enumerate([
        ("Ineligible Ian", 9, [{"name": "SQL", "evidence": "SQL warehouses"}]),
        ("Unknown Uma", None, None),
        ("Eligible Eve", 9, None),
    ]):
        e = make_expert(f"r{i}@test.dev", name)
        extra = {"years_experience": years, "phone": f"+1 555 010 00{i}"}
        if skills:
            extra["skills"] = skills
        e.ok("PUT", "/api/v1/me/profile", json=profile_body(name=name, **extra))
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json={"name": "Ordering", "mandatory_skills": ["Python"], "min_years_experience": 5})
    drain()
    res = ops.ok("GET", f"/api/v1/ops/projects/{p['id']}/matches")["results"]
    assert [(r["name"], r["eligibility"]) for r in res] == [
        ("Eligible Eve", "eligible"), ("Unknown Uma", "unknown"), ("Ineligible Ian", "ineligible")]


def test_expired_assessment_blocks_assignment_and_can_be_retaken(ops):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=QUIZ)
    expert, eid = onboarded(ops)
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json={"name": "Tested project", "assessment_version_ids": [quiz["latest"]["id"]]})
    m = invite_and_accept(ops, expert, eid, p["id"])
    step = expert.ok("GET", "/api/v1/me/projects")[0]["steps"][0]
    assert answer_quiz(expert, step["requirement_id"])["status"] == "passed"
    ready = ops.ok("GET", f"/api/v1/ops/projects/{p['id']}")["memberships"][0]
    assert ready["status"] == "ready" and ready["blockers"] == []

    clock.set_now(clock.now() + timedelta(days=400))  # past the 365-day validity
    for client, email in ((ops, "ops@test.dev"), (expert, "grace@test.dev")):  # sessions expired too
        client.ok("POST", "/api/v1/auth/login", json={"email": email, "password": "password123"})
    r = ops.post(f"/api/v1/ops/memberships/{m['id']}/assign")
    assert r.status_code == 409 and codes(r) == {"project_test_expired"}
    assert ops.ok("GET", f"/api/v1/ops/projects/{p['id']}")["memberships"][0]["steps"][0]["status"] == "expired"

    # The expert can retake the expired step (one attempt left), and assignment then succeeds.
    assert answer_quiz(expert, step["requirement_id"])["status"] == "passed"
    assert ops.ok("POST", f"/api/v1/ops/memberships/{m['id']}/assign")["status"] == "assigned"


def test_terms_acceptance_checked_on_the_terms_not_the_status(ops):
    expert, eid = onboarded(ops)
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json={"name": "Terms check"})
    m = invite_and_accept(ops, expert, eid, p["id"])
    with SessionLocal() as db:  # e.g. a data fix or a future terms revision left the current terms unaccepted
        mem = db.scalar(select(ProjectMembership).where(ProjectMembership.id == m["id"]))
        assert mem.status == "ready"
        mem.current_terms.accepted_at = None
        db.commit()
    r = ops.post(f"/api/v1/ops/memberships/{m['id']}/assign")
    assert r.status_code == 409 and codes(r) == {"terms_not_accepted"}


@pytest.mark.parametrize("quote, ok", [
    ("Built Python data pipelines", True),
    ("built   python data-pipelines", True),  # whitespace/punctuation/case differences are tolerated
    ("Built Python data pipelines and led a team of forty engineers at Google", False),  # true prefix, invented tail
    ("", False),
    ("Kubernetes", False),
])
def test_evidence_must_match_the_whole_quote(quote, ok):
    cv = _norm("Ada Lovelace\nSenior Data Engineer\nBuilt Python data pipelines and SQL warehouses.")
    assert evidence_supported(quote, cv) is ok


def test_stale_project_and_profile_embeddings_are_not_used(ops, monkeypatch):
    e = make_expert("emb@test.dev", "Emma Bedding")
    e.ok("PUT", "/api/v1/me/profile", json=profile_body(name="Emma Bedding"))
    eid = e.ok("GET", "/api/v1/auth/me")["expert_id"]
    body = {"name": "Data pipelines", "description": "Python data pipelines and SQL warehouses"}
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json=body)  # no domains: the domain feature is semantic only

    def row():
        res = ops.ok("GET", f"/api/v1/ops/projects/{p['id']}/matches")
        return res, next(r for r in res["results"] if r["expert_id"] == eid)

    res, r = row()
    assert res["embedding_current"] is False and r["features"]["domain"] is None  # not embedded yet
    drain()
    res, r = row()
    assert res["embedding_current"] is True and r["features"]["domain"] is not None

    # Project text changes: its vector no longer describes it until the worker recomputes it.
    ops.ok("PUT", f"/api/v1/ops/projects/{p['id']}", json={**body, "description": "Clinical medicine review"})
    res, r = row()
    assert res["embedding_current"] is False and r["features"]["domain"] is None
    drain()
    assert row()[0]["embedding_current"] is True

    # Profile changes: the expert's old vector is ignored until re-embedded.
    e.ok("PUT", "/api/v1/me/profile", json=profile_body(name="Emma Bedding", headline="Clinical reviewer"))
    assert row()[1]["features"]["domain"] is None
    drain()
    assert row()[1]["features"]["domain"] is not None

    # A different configured embedding space: nothing from the old space is compared.
    from app.integrations.ai.fixture_provider import FixtureEmbedder
    from app.modules.intelligence import matching
    from app.modules.projects import router

    class OtherSpace(FixtureEmbedder):
        space_id = "openrouter:some/other-model:1024"

    monkeypatch.setattr(matching, "get_embedder", lambda: OtherSpace())
    monkeypatch.setattr(router, "get_embedder", lambda: OtherSpace())
    res, r = row()
    assert res["embedding_current"] is False and res["embedding_space"] == OtherSpace.space_id
    assert r["features"]["domain"] is None


def test_profile_can_be_resaved_with_the_same_domains(expert):
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    again = expert.ok("PUT", "/api/v1/me/profile", json=profile_body(summary="Updated summary"))
    assert again["profile_version"] == 2 and [d["name"] for d in again["domains"]] == ["Software engineering"]


def test_mandatory_skill_aliases_match_the_catalogue(ops):
    expert, eid = onboarded(ops)  # has Python; the catalogue lists "py" as an alias
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json={"name": "Alias check", "mandatory_skills": ["py"]})
    m = invite_and_accept(ops, expert, eid, p["id"])
    assert ops.ok("POST", f"/api/v1/ops/memberships/{m['id']}/assign")["status"] == "assigned"


def test_expert_view_does_not_include_the_ops_override_record(ops, admin):
    expert, eid = onboarded(ops, skills=[{"name": "SQL", "evidence": "SQL warehouses"}])
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json={"name": "Hidden override", "mandatory_skills": ["Rust"]})
    m = invite_and_accept(ops, expert, eid, p["id"])
    admin.ok("POST", f"/api/v1/ops/memberships/{m['id']}/assign",
             json={"override": {"reason": "Internal rationale for ops eyes", "messages": ["Missing mandatory skill(s): Rust"]}})
    mine = expert.ok("GET", "/api/v1/me/projects")[0]
    assert mine["status"] == "assigned" and mine["eligibility_override"] is None


def test_expired_pass_moves_application_back_to_assessing(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=QUIZ)
    job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": "Pool", "assessment_version_ids": [quiz["latest"]["id"]]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    req = app["steps"][0]["requirement_id"]
    answer_quiz(expert, req)
    assert expert.ok("GET", f"/api/v1/me/applications/{app['id']}")["status"] == "under_review"
    clock.set_now(clock.now() + timedelta(days=400))
    expert.ok("POST", "/api/v1/auth/login", json={"email": "ada@test.dev", "password": "password123"})
    expert.ok("POST", f"/api/v1/assessment-requirements/{req}/start")  # retake reopens the step
    assert expert.ok("GET", f"/api/v1/me/applications/{app['id']}")["status"] == "assessing"


def test_overlong_written_answers_are_refused_not_truncated(ops, expert):
    from app.integrations.ai.prompts import MAX_ANSWER_CHARS

    written = {"name": "Essay", "skill_tags": [], "version": {"passing_score": 50, "questions": [
        {"id": "w1", "type": "long_text", "prompt": "Explain your approach", "points": 1,
         "rubric": [{"criterion": "Accuracy", "weight": 1}]}]}}
    a = ops.ok("POST", "/api/v1/ops/assessments", 201, json=written)
    job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": "Writers", "assessment_version_ids": [a["latest"]["id"]]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    att = expert.ok("POST", f"/api/v1/assessment-requirements/{app['steps'][0]['requirement_id']}/start")
    r = expert.post(f"/api/v1/me/attempts/{att['id']}/submit", json={"declarations": decl(expert, att['id']), "answers": {"w1": "x" * (MAX_ANSWER_CHARS + 1)}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "answer_too_long"
    assert expert.ok("POST", f"/api/v1/me/attempts/{att['id']}/submit", json={"declarations": decl(expert, att['id']), "answers": {"w1": "A full answer"}})["status"] == "grading"


def test_reembed_events_are_refused_by_a_worker_in_another_space():
    from app.integrations.ai.base import AIConfigError
    from app.workers.handlers import HANDLERS

    with SessionLocal() as db, pytest.raises(AIConfigError, match="embedding space"):
        HANDLERS["project.changed"](db, {"project_id": "00000000-0000-0000-0000-000000000000", "embedding_space": "openrouter:x/y:1024"})


def test_stale_link_to_an_expired_pass_is_repaired_and_kept(ops, expert):
    """A step still linked to an expired pass is re-pointed at another valid pass, and the repair is saved
    even though starting the step is then refused as already satisfied."""
    from app.modules.assessments.models import AssessmentAttempt, AssessmentRequirement

    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=QUIZ)
    job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": "Pool", "assessment_version_ids": [quiz["latest"]["id"]]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    req_id = app["steps"][0]["requirement_id"]
    answer_quiz(expert, req_id)

    with SessionLocal() as db:  # the linked pass expires; a second, still-valid pass exists on the same version
        req = db.get(AssessmentRequirement, req_id)
        old = db.get(AssessmentAttempt, req.satisfying_attempt_id)
        old.valid_until = clock.now() - timedelta(days=1)
        new = AssessmentAttempt(
            expert_id=old.expert_id, version_id=old.version_id, attempt_no=old.attempt_no + 1, status="passed",
            started_at=clock.now(), submitted_at=clock.now(), answers={}, final_score=90,
            valid_until=clock.now() + timedelta(days=30),
        )
        db.add(new)
        db.commit()
        old_id, new_id = old.id, new.id

    r = expert.post(f"/api/v1/assessment-requirements/{req_id}/start")
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_satisfied"
    with SessionLocal() as db:
        req = db.get(AssessmentRequirement, req_id)
        assert req.status == "satisfied" and req.satisfying_attempt_id == new_id != old_id


@pytest.mark.parametrize("jobs,expected", [
    ([{"start": "2019", "end": "2022"}, {"start": "2022", "end": "present"}], 7),
    ([{"start": "2016-03", "end": "2021-03"}, {"start": "2018", "end": "2020"}], 5),  # overlap counted once
    ([{"start": "2010", "end": "2012"}, {"start": "2020", "end": "2023"}], 5),  # gap not counted
    ([{"start": "2019", "end": None}], None),  # unusable end date
    ([{"start": "around 2019", "end": "present"}], None),
    ([{"start": "2020-00", "end": "2021-12"}], None),  # month 00 is not a month
    ([{"start": "2020-13", "end": "2021-12"}], None),
    ([{"start": "2020-01", "end": "2028-01"}], 6),  # future end capped at the reference date
    ([{"start": "2020", "end": "2022"}, {"start": "2027", "end": "2029"}], 2),  # a role not started yet adds nothing
    ([], None),
])
def test_years_derived_from_employment_dates(jobs, expected):
    from datetime import date

    from app.modules.experts.cv import years_from_employment

    assert years_from_employment(jobs, date(2026, 12, 6)) == expected


def test_finalize_profile_keeps_model_years_and_fills_missing_ones():
    from datetime import date

    from app.modules.experts.cv import finalize_profile

    base = {"skills": [], "domains": [], "employment": [{"start": "2020", "end": "present"}]}
    assert finalize_profile({**base, "years_experience": 4}, "", date(2026, 12, 6))["years_experience"] == 4
    filled = finalize_profile({**base, "years_experience": None}, "", date(2026, 12, 6))
    assert filled["years_experience"] == 6 and filled["years_experience_source"] == "employment_dates"


def test_wrong_space_event_is_handed_back_without_charging_an_attempt():
    from app.modules.outbox.models import OutboxEvent
    from app.modules.outbox.service import enqueue
    from app.workers.main import run_db_once

    with SessionLocal() as db:
        enqueue(db, "project.changed", {"project_id": "00000000-0000-0000-0000-000000000000",
                                        "embedding_space": "openrouter:x/y:1024"}, "reembed-wrong-space")
        db.commit()
    run_db_once()
    with SessionLocal() as db:
        ev = db.scalar(select(OutboxEvent).where(OutboxEvent.topic == "project.changed"))
        assert ev.status == "pending" and ev.attempts == 0
        assert "embedding space" in ev.last_error and ev.available_at > clock.now() + timedelta(minutes=4)


def test_billed_failures_keep_their_usage_per_attempt(monkeypatch):
    from app.integrations.ai.base import AIOutputError
    from app.modules.audit.models import AuditEvent
    from app.modules.outbox.service import enqueue
    from app.workers import handlers, main

    def billed_but_invalid(db, p):
        raise AIOutputError("invalid output", usage={"model": "m", "prompt_tokens": 10, "completion_tokens": 5, "cost_usd": 0.001})

    monkeypatch.setitem(handlers.HANDLERS, "attempt.submitted", billed_but_invalid)
    with SessionLocal() as db:
        enqueue(db, "attempt.submitted", {"attempt_id": "00000000-0000-0000-0000-000000000000"}, "billed-failure")
        db.commit()
    main.run_db_once()
    clock.set_now(clock.now() + timedelta(minutes=5))
    main.run_db_once()
    with SessionLocal() as db:
        rows = db.scalars(select(AuditEvent).where(AuditEvent.action == "ai_call_failed").order_by(AuditEvent.created_at)).all()
        assert [r.meta["attempt"] for r in rows] == [1, 2]
        assert all(r.meta["cost_usd"] == 0.001 and r.meta["prompt_tokens"] == 10 for r in rows)


def test_expired_pass_with_no_attempts_left_fails_the_step_instead_of_waiting(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json={**QUIZ, "version": {**QUIZ["version"], "max_attempts": 1}})
    job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": "Pool", "assessment_version_ids": [quiz["latest"]["id"]]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    req = app["steps"][0]["requirement_id"]
    answer_quiz(expert, req)
    clock.set_now(clock.now() + timedelta(days=400))
    for client, email in ((ops, "ops@test.dev"), (expert, "ada@test.dev")):
        client.ok("POST", "/api/v1/auth/login", json={"email": email, "password": "password123"})

    r = ops.post(f"/api/v1/ops/applications/{app['id']}/decision", json={"decision": "accept"})
    assert r.status_code == 409 and codes(r) == {"assessment_expired"}
    # The refused accept applies the expiry at once: no attempt is left, so the step fails and the application closes.
    shown = expert.ok("GET", f"/api/v1/me/applications/{app['id']}")
    assert shown["status"] == "rejected" and shown["steps"][0]["status"] == "failed"

    r = expert.post(f"/api/v1/assessment-requirements/{req}/start")
    assert r.status_code == 409 and r.json()["error"]["code"] == "parent_closed"


def test_expired_step_stays_open_while_a_sibling_retake_is_unresolved(ops, expert):
    """Two applications share an expired pass; the last retake started through one keeps the other pending, and
    its pass then satisfies both."""
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=QUIZ)  # max_attempts 2
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    apps = []
    for title in ("Pool A", "Pool B"):
        job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": title, "assessment_version_ids": [quiz["latest"]["id"]]})
        ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
        apps.append(expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={}))
    a, b = (x["steps"][0]["requirement_id"] for x in apps)
    answer_quiz(expert, a)  # attempt 1 passes; B carries it over
    clock.set_now(clock.now() + timedelta(days=400))
    expert.ok("POST", "/api/v1/auth/login", json={"email": "ada@test.dev", "password": "password123"})
    att = expert.ok("POST", f"/api/v1/assessment-requirements/{a}/start")  # attempt 2 of 2, in progress
    step_b = expert.ok("GET", f"/api/v1/me/applications/{apps[1]['id']}")["steps"][0]
    assert step_b["status"] == "expired" and step_b["latest_attempt"]["id"] == att["id"]  # B's page offers Resume
    resumed = expert.ok("POST", f"/api/v1/assessment-requirements/{b}/start")  # B reopens and resumes it
    assert resumed["id"] == att["id"]
    assert expert.ok("GET", f"/api/v1/me/applications/{apps[1]['id']}")["status"] == "assessing"
    expert.ok("POST", f"/api/v1/me/attempts/{att['id']}/submit", json={"declarations": decl(expert, att['id']), "answers": {"q1": "b", "q2": ["a", "c"]}})
    for x in apps:
        assert expert.ok("GET", f"/api/v1/me/applications/{x['id']}")["status"] == "under_review"


def test_overridden_pass_is_on_the_step_when_a_rejected_application_is_reopened(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json={**QUIZ, "version": {**QUIZ["version"], "max_attempts": 1}})
    job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": "Pool", "assessment_version_ids": [quiz["latest"]["id"]]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    failed = answer_quiz(expert, app["steps"][0]["requirement_id"], correct=False)
    assert expert.ok("GET", f"/api/v1/me/applications/{app['id']}")["status"] == "rejected"
    ops.ok("POST", f"/api/v1/ops/attempts/{failed['id']}/review", json={"outcome": "passed", "final_score": 80, "reason": "Marking error"})
    ops.ok("POST", f"/api/v1/ops/applications/{app['id']}/decision", json={"decision": "reopen", "reason": "Marking error fixed"})
    assert ops.ok("POST", f"/api/v1/ops/applications/{app['id']}/decision", json={"decision": "accept"})["status"] == "accepted"


def test_unstarted_claim_is_released_after_the_short_backoff():
    from app.modules.outbox.models import OutboxEvent
    from app.modules.outbox.service import enqueue
    from app.workers.main import RELEASE_BACKOFF, _release_unstarted

    with SessionLocal() as db:
        enqueue(db, "project.changed", {"project_id": "00000000-0000-0000-0000-000000000000"}, "unstarted-claim")
        db.flush()
        ev = db.scalar(select(OutboxEvent).where(OutboxEvent.idempotency_key == "unstarted-claim"))
        claimed_at = clock.now()
        ev.status, ev.available_at = "dispatched", claimed_at
        db.commit()
        eid = ev.id
    _release_unstarted(eid, claimed_at)
    with SessionLocal() as db:
        ev = db.get(OutboxEvent, eid)
        assert ev.status == "pending" and ev.attempts == 0 and ev.available_at >= claimed_at + RELEASE_BACKOFF


def test_wrong_space_event_is_failed_once_no_compatible_worker_appears():
    from app.modules.outbox.models import OutboxEvent
    from app.modules.outbox.service import enqueue
    from app.workers.main import WRONG_WORKER_GIVE_UP, run_db_once

    with SessionLocal() as db:
        enqueue(db, "project.changed", {"project_id": "00000000-0000-0000-0000-000000000000",
                                        "embedding_space": "openrouter:x/y:1024"}, "reembed-retired-space")
        db.commit()
    clock.set_now(clock.now() + timedelta(days=3))  # a long backlog before any delivery doesn't count
    run_db_once()
    with SessionLocal() as db:
        ev = db.scalar(select(OutboxEvent).where(OutboxEvent.topic == "project.changed"))
        assert ev.status == "pending" and "_first_handed_back_at" in ev.payload
    clock.set_now(clock.now() + WRONG_WORKER_GIVE_UP + timedelta(minutes=1))
    run_db_once()
    with SessionLocal() as db:
        ev = db.scalar(select(OutboxEvent).where(OutboxEvent.topic == "project.changed"))
        assert ev.status == "failed" and ev.attempts == 0 and "No compatible worker" in ev.last_error


def test_steps_of_a_withdrawn_application_cannot_be_retaken(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=QUIZ)
    job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": "Pool", "assessment_version_ids": [quiz["latest"]["id"]]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    req = app["steps"][0]["requirement_id"]
    answer_quiz(expert, req)
    expert.ok("POST", f"/api/v1/me/applications/{app['id']}/withdraw")
    clock.set_now(clock.now() + timedelta(days=400))
    expert.ok("POST", "/api/v1/auth/login", json={"email": "ada@test.dev", "password": "password123"})
    r = expert.post(f"/api/v1/assessment-requirements/{req}/start")
    assert r.status_code == 409 and r.json()["error"]["code"] == "parent_closed"


def test_membership_refresh_does_not_undo_a_concurrent_removal(ops):
    """The expiry repair re-reads the membership under a lock, so a removal committed meanwhile is kept."""
    from app.modules.assessments.models import AssessmentRequirement
    from app.modules.projects.service import refresh_membership

    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=QUIZ)
    expert, eid = onboarded(ops)
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json={"name": "Tested project", "assessment_version_ids": [quiz["latest"]["id"]]})
    m = invite_and_accept(ops, expert, eid, p["id"])
    step = expert.ok("GET", "/api/v1/me/projects")[0]["steps"][0]
    answer_quiz(expert, step["requirement_id"])
    mid, rid = uuid.UUID(m["id"]), uuid.UUID(step["requirement_id"])
    with SessionLocal() as stale, SessionLocal() as other:
        cached = stale.get(ProjectMembership, mid)  # held, so the session keeps this stale copy
        assert cached.status == "ready"
        other.get(ProjectMembership, mid).status = "removed"
        other.commit()
        stale.get(AssessmentRequirement, rid).status = "pending"  # the repair reopened the step
        refresh_membership(stale, mid)
        stale.commit()
    with SessionLocal() as db:
        assert db.get(ProjectMembership, mid).status == "removed"


def test_attempt_cannot_be_submitted_after_its_application_is_withdrawn(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=QUIZ)
    job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": "Pool", "assessment_version_ids": [quiz["latest"]["id"]]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    att = expert.ok("POST", f"/api/v1/assessment-requirements/{app['steps'][0]['requirement_id']}/start")
    expert.ok("POST", f"/api/v1/me/applications/{app['id']}/withdraw")
    r = expert.post(f"/api/v1/me/attempts/{att['id']}/submit", json={"declarations": decl(expert, att['id']), "answers": {}})
    assert r.status_code == 409 and r.json()["error"]["code"] == "parent_closed"


def test_reversed_old_pass_does_not_fail_a_sibling_while_the_last_retake_is_open(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=QUIZ)  # max_attempts 2
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    apps = []
    for title in ("Pool A", "Pool B"):
        job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": title, "assessment_version_ids": [quiz["latest"]["id"]]})
        ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
        apps.append(expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={}))
    a = apps[0]["steps"][0]["requirement_id"]
    first = answer_quiz(expert, a)  # attempt 1 passes; B carries it over
    clock.set_now(clock.now() + timedelta(days=400))
    for client, email in ((ops, "ops@test.dev"), (expert, "ada@test.dev")):
        client.ok("POST", "/api/v1/auth/login", json={"email": email, "password": "password123"})
    expert.ok("POST", f"/api/v1/assessment-requirements/{a}/start")  # attempt 2 of 2, still open
    ops.ok("POST", f"/api/v1/ops/attempts/{first['id']}/review", json={"outcome": "failed", "final_score": 10, "reason": "Re-marked"})
    b = expert.ok("GET", f"/api/v1/me/applications/{apps[1]['id']}")
    assert b["status"] != "rejected" and b["steps"][0]["status"] == "pending"
