"""Milestone 1: assessment drafting, publication, practical submissions, pilot reviews, extra attempts,
acknowledgements and the expired-pass search filter."""
from datetime import timedelta

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.integrations.ai.base import AIOutputError, StructuredResult
from app.modules.ai_usage.models import AiCall
from app.modules.assessments.generation import GeneratedAssessment
from tests.conftest import make_expert, decl
from tests.test_journey import QUIZ, answer_quiz, profile_body

PRACTICAL = {
    "name": "Slide deck review (practical)",
    "skill_tags": ["Presentations"],
    "version": {
        "instructions": "Review the attached deck and upload your annotated copy.",
        "deliverables": ["Annotated deck as PDF"],
        "policy": {"permitted_tools": "No AI assistants", "confidentiality": "Used only to assess you"},
        "passing_score": 60, "max_attempts": 1,
        "questions": [
            {"id": "q1", "type": "numeric", "prompt": "How many slides contain a factual error?", "correct_value": 3, "tolerance": 0, "required": True},
            {"id": "q2", "type": "url", "prompt": "Link to a public deck you made", "required": False},
            {"id": "q3", "type": "file", "prompt": "Upload your annotated deck", "required": True, "allowed_types": ["pdf"],
             "rubric": [{"criterion": "Errors found", "weight": 1, "guidance": "All three"}]},
        ],
    },
}
PDF = b"%PDF-1.4 annotated deck"


def confirmed_expert(email="ada@test.dev", name="Ada Lovelace"):
    e = make_expert(email, name)
    e.ok("PUT", "/api/v1/me/profile", json=profile_body(name=name))
    return e, e.ok("GET", "/api/v1/auth/me")["expert_id"]


def job_with(ops, version_id, title="Deck reviewer"):
    job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": title, "assessment_version_ids": [version_id]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
    return job


def test_generated_draft_is_editable_then_published_and_immutable(ops):
    d = ops.ok("POST", "/api/v1/ops/assessments/generate", 201, json={
        "skills": ["Python", "SQL"], "task_type": "review model-written code", "kind": "practical", "question_count": 3})
    v = d["versions_full"][0]
    assert v["status"] == "draft" and v["generation"]["source"] == "template"  # fixture mode: labelled template
    assert any(q["type"] == "file" for q in v["questions"]) and d["latest"] is None
    # A draft can't be attached to a job
    r = ops.post("/api/v1/ops/jobs", json={"job_type": "evergreen", "title": "Draft check", "assessment_version_ids": [v["id"]]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "version_not_published"
    # Edit the draft, then publish
    body = {k: v[k] for k in ("instructions", "deliverables", "policy", "questions", "passing_score", "max_attempts", "validity_days")}
    body["instructions"] = "Edited by ops"
    ops.ok("PUT", f"/api/v1/ops/assessment-versions/{v['id']}", json=body)
    d = ops.ok("POST", f"/api/v1/ops/assessment-versions/{v['id']}/publish")
    assert d["versions_full"][0]["status"] == "published" and d["latest"]["id"] == v["id"]
    r = ops.put(f"/api/v1/ops/assessment-versions/{v['id']}", json=body)
    assert r.status_code == 409 and r.json()["error"]["code"] == "version_published"
    job_with(ops, v["id"])


def test_ai_generation_drops_invalid_questions_and_records_usage(ops, monkeypatch):
    good = {"id": "q1", "type": "mcq", "prompt": "Which is a list?", "points": 1, "required": True,
            "options": [{"id": "a", "text": "[]"}, {"id": "b", "text": "()"}], "correct": ["a"], "correct_value": None,
            "tolerance": None, "allowed_types": [], "rubric": []}
    bad = {**good, "id": "q2", "correct": ["z"]}  # answer key not among the options
    bad_file = {**good, "id": "MODEL-ID", "type": "file", "options": [], "correct": [], "allowed_types": ["MODEL-TEXT"]}
    out = GeneratedAssessment(name="Python check", description="d", instructions="i", deliverables=[], questions=[good, bad, bad_file],
                              passing_score=70, time_limit_minutes=20, permitted_tools="docs", confidentiality="c")

    class Fake:
        name = "openrouter"

        def structured(self, capability, system, user, tool, schema):
            assert capability == "assessment_generation" and "<brief>" in user
            return StructuredResult(output=out, source="ai", model_id="anthropic/claude-haiku-5.5",
                                    usage={"prompt_tokens": 900, "completion_tokens": 400, "cost_usd": 0.0003, "latency_ms": 1200})

    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: Fake())
    d = ops.ok("POST", "/api/v1/ops/assessments/generate", 201, json={"skills": ["Python"], "kind": "quiz"})
    v = d["versions_full"][0]
    assert [q["id"] for q in v["questions"]] == ["q1"] and v["generation_full"]["dropped_questions"] == 2
    # The reason names the question and the rule, never the model's text.
    reasons = v["generation_full"]["dropped_reasons"]
    assert {r.split(":")[0] for r in reasons} == {"question 2", "question 3"}
    assert not any("MODEL" in r for r in reasons), reasons
    assert v["generation_full"]["model"] == "anthropic/claude-haiku-5.5"
    with SessionLocal() as db:
        call = db.scalar(select(AiCall))
        assert call.capability == "assessment_generation" and call.status == "ok" and call.prompt_tokens == 900


def test_ai_failure_is_reported_and_its_usage_kept(ops, monkeypatch):
    class Failing:
        name = "openrouter"

        def structured(self, *a):
            raise AIOutputError("Structured output failed validation", {"model": "m", "prompt_tokens": 10, "cost_usd": 0.0001})

    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: Failing())
    r = ops.post("/api/v1/ops/assessments/generate", json={"skills": ["Python"]})
    assert r.status_code == 502 and r.json()["error"]["code"] == "ai_unavailable"
    with SessionLocal() as db:
        call = db.scalar(select(AiCall))
        assert call.status == "error" and call.error_kind == "AIOutputError" and call.prompt_tokens == 10
    assert ops.ok("GET", "/api/v1/ops/assessments") == []  # nothing half-created


def test_practical_submission_validation_storage_and_human_review(ops, expert):
    a = ops.ok("POST", "/api/v1/ops/assessments", 201, json=PRACTICAL)
    assert a["kind"] == "practical"
    job = job_with(ops, a["latest"]["id"])
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    req = app["steps"][0]["requirement_id"]
    # The rules must be acknowledged first
    r = expert.post(f"/api/v1/assessment-requirements/{req}/start")
    assert r.status_code == 409 and r.json()["error"]["code"] == "acknowledgement_required"
    assert "No AI assistants" in expert.ok("GET", f"/api/v1/assessment-requirements/{req}/policy")["policy_text"]
    att = expert.ok("POST", f"/api/v1/assessment-requirements/{req}/start", json={"acknowledge_policy": True})
    assert "correct_value" not in str(att["questions"]) and att["questions"][2]["allowed_types"] == ["pdf"]
    # Required answers and file checks
    r = expert.post(f"/api/v1/me/attempts/{att['id']}/submit", json={"declarations": decl(expert, att['id']), "answers": {"q2": "not a link"}})
    assert r.status_code == 422 and "q1 is required" in r.json()["error"]["message"] and "q3 is required" in r.json()["error"]["message"]
    up = f"/api/v1/me/attempts/{att['id']}/files"
    r = expert.post(up, data={"question_id": "q3"}, files={"file": ("deck.docx", PDF, "application/pdf")})
    assert r.status_code == 415  # type not allowed for this question
    r = expert.post(up, data={"question_id": "q3"}, files={"file": ("deck.pdf", b"<html>not a pdf", "application/pdf")})
    assert r.status_code == 415 and r.json()["error"]["code"] == "file_content_mismatch"
    f = expert.ok("POST", up, 201, data={"question_id": "q3"}, files={"file": ("deck.pdf", PDF, "application/pdf")})
    # Another expert can't download it; ops can once it is submitted (before that it is the expert's private draft)
    other = make_expert("eve@test.dev", "Eve")
    assert other.get(f"/api/v1/attempt-files/{f['id']}/download").status_code == 404
    assert ops.get(f"/api/v1/attempt-files/{f['id']}/download").status_code == 404
    res = expert.ok("POST", f"/api/v1/me/attempts/{att['id']}/submit", json={"declarations": decl(expert, att['id']), "answers": {"q1": "3", "q2": "https://example.com/deck"}})
    assert res["status"] == "awaiting_review"  # practical work always waits for a person
    assert ops.get(f"/api/v1/attempt-files/{f['id']}/download").content == PDF
    detail = ops.ok("GET", f"/api/v1/ops/attempts/{att['id']}")
    assert detail["answers"]["q3"] == f["id"] and detail["breakdown"][0]["earned"] == 1 and detail["files"][0]["filename"] == "deck.pdf"
    r = ops.post(f"/api/v1/ops/attempts/{att['id']}/review", json={"outcome": "passed"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "score_required"
    ops.ok("POST", f"/api/v1/ops/attempts/{att['id']}/review", json={"outcome": "passed", "final_score": 80})
    assert expert.ok("GET", f"/api/v1/me/applications/{app['id']}")["status"] == "under_review"


def test_pilot_reviewer_sees_only_their_draft_and_cannot_take_it(ops):
    reviewer, rid = confirmed_expert("rita@test.dev", "Rita Reviewer")
    d = ops.ok("POST", "/api/v1/ops/assessments", 201, json={**QUIZ, "draft": True})
    vid = d["versions"][0]["id"]
    other = ops.ok("POST", "/api/v1/ops/assessments", 201, json={**QUIZ, "name": "Other draft", "draft": True})
    p = ops.ok("POST", f"/api/v1/ops/assessment-versions/{vid}/pilots", 201, json={"expert_id": rid})
    mine = reviewer.ok("GET", "/api/v1/me/pilot-reviews")
    assert [m["assessment"] for m in mine] == ["Python fundamentals"]
    view = reviewer.ok("GET", f"/api/v1/me/pilot-reviews/{p['id']}")
    assert view["questions"][0]["correct"] == ["b"]  # reviewers check the key
    stranger = make_expert("sam@test.dev", "Sam")
    assert stranger.get(f"/api/v1/me/pilot-reviews/{p['id']}").status_code == 404
    reviewer.ok("POST", f"/api/v1/me/pilot-reviews/{p['id']}", json={"clarity_rating": 4, "difficulty_rating": 3, "feedback": "Q2 is ambiguous about str."})
    pilots = ops.ok("GET", f"/api/v1/ops/assessments/{d['id']}")["versions_full"][0]["pilot_reviews"]
    assert pilots[0]["status"] == "submitted" and "ambiguous" in pilots[0]["feedback"]
    assert other["id"] != d["id"]
    ops.ok("POST", f"/api/v1/ops/assessment-versions/{vid}/publish")
    job = job_with(ops, vid)
    app = reviewer.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    r = reviewer.post(f"/api/v1/assessment-requirements/{app['steps'][0]['requirement_id']}/start")
    assert r.status_code == 409 and r.json()["error"]["code"] == "pilot_reviewer"


def test_extra_attempt_reopens_an_exhausted_application_and_keeps_history(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json={**QUIZ, "version": {**QUIZ["version"], "max_attempts": 1}})
    job = job_with(ops, quiz["latest"]["id"], "Python")
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    eid = expert.ok("GET", "/api/v1/auth/me")["expert_id"]
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    req = app["steps"][0]["requirement_id"]
    assert answer_quiz(expert, req, correct=False)["status"] == "failed"
    assert expert.ok("GET", f"/api/v1/me/applications/{app['id']}")["status"] == "rejected"
    r = ops.post(f"/api/v1/ops/experts/{eid}/assessment-versions/{quiz['latest']['id']}/grant-attempt", json={"reason": "short"})
    assert r.status_code == 422
    g = ops.ok("POST", f"/api/v1/ops/experts/{eid}/assessment-versions/{quiz['latest']['id']}/grant-attempt", 201,
               json={"reason": "Connection dropped during the first attempt"})
    assert g["allowed"] == 2
    a = expert.ok("GET", f"/api/v1/me/applications/{app['id']}")
    assert a["status"] == "assessing" and a["steps"][0]["max_attempts"] == 2
    res = answer_quiz(expert, req, correct=True)
    assert res["status"] == "passed" and res["attempt_no"] == 2
    rec = ops.ok("GET", f"/api/v1/ops/experts/{eid}")
    assert "attempt_granted" in {e["action"] for e in rec["timeline"]}


def test_expired_passes_do_not_meet_a_minimum_score(ops, expert):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=QUIZ)
    job = job_with(ops, quiz["latest"]["id"], "Python")
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    answer_quiz(expert, app["steps"][0]["requirement_id"])
    assert len(ops.ok("GET", "/api/v1/ops/talent", params={"min_score": 90})) == 1
    clock.set_now(clock.now() + timedelta(days=400))
    ops.ok("POST", "/api/v1/auth/login", json={"email": "ops@test.dev", "password": "password123"})  # session expired too
    assert ops.ok("GET", "/api/v1/ops/talent", params={"min_score": 90}) == []
    assert ops.ok("GET", "/api/v1/ops/talent", params={"assessment_id": quiz["id"]}) == []


def test_notices_are_acknowledged_at_sign_up_and_support_requests_reach_ops(ops):
    from tests.conftest import Api

    e = Api()
    e.ok("POST", "/api/v1/auth/register", 201, json={"email": "n@test.dev", "password": "password123", "full_name": "Nia",
                                                      "acknowledged_notices": ["privacy_notice", "ai_processing", "bogus"]})
    assert e.ok("GET", "/api/v1/me/acknowledgements") == {"privacy_notice": True, "ai_processing": True}
    e.ok("POST", "/api/v1/me/support-requests", 201, json={"category": "assessment_adjustment", "message": "I need extra time (dyslexia).",
                                                          "context": {"route": "/expert/applications", "secret": "x"}})
    open_reqs = ops.ok("GET", "/api/v1/ops/support-requests")
    assert open_reqs[0]["category"] == "assessment_adjustment" and "secret" not in open_reqs[0]["context"]
    ops.ok("POST", f"/api/v1/ops/support-requests/{open_reqs[0]['id']}/resolve", json={"resolution": "Granted 30 extra minutes."})
    assert e.ok("GET", "/api/v1/me/support-requests")[0]["status"] == "resolved"
