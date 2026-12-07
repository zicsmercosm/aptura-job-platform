"""Acceptance checks requested by the independent QA audit that no other test covered directly."""
import json

from tests.conftest import decl
from tests.test_invariants import _apply, _job
from tests.test_journey import QUIZ


def test_answer_keys_and_grading_guidance_never_reach_the_candidate(ops, expert):
    """Acceptance (QA audit): the candidate's attempt, before and after submitting, carries no answer key, numeric
    answer, tolerance or rubric guidance; ops still see them."""
    body = {**QUIZ, "name": "Key secrecy", "version": {**QUIZ["version"], "questions": QUIZ["version"]["questions"] + [
        {"id": "q3", "type": "numeric", "prompt": "What is 6 x 7?", "correct_value": 42, "tolerance": 0.5},
        {"id": "q4", "type": "short_text", "prompt": "Explain a tuple.",
         "rubric": [{"criterion": "Correctness", "weight": 1, "guidance": "SECRET-GUIDANCE mentions immutability"}]},
    ]}}
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=body)
    req = _apply(expert, _job(ops, quiz["latest"]["id"], "Keys"))["steps"][0]["requirement_id"]
    att = expert.ok("POST", f"/api/v1/assessment-requirements/{req}/start")

    def leaks(payload) -> list[str]:
        blob = json.dumps(payload)
        return [k for k in ('"correct"', '"correct_value"', '"tolerance"', "SECRET-GUIDANCE", '"guidance"') if k in blob]

    assert leaks(att) == []
    assert leaks(expert.ok("GET", f"/api/v1/me/attempts/{att['id']}")) == []
    expert.ok("POST", f"/api/v1/me/attempts/{att['id']}/submit",
              json={"answers": {"q1": "b", "q2": ["a", "c"], "q3": "42", "q4": "Immutable sequence."}, "declarations": decl(expert, att["id"])})
    assert leaks(expert.ok("GET", f"/api/v1/me/attempts/{att['id']}")) == []
    # Ops keep the key.
    full = ops.ok("GET", f"/api/v1/ops/assessments/{quiz['id']}")
    assert "SECRET-GUIDANCE" in str(full)


def test_profile_api_and_form_share_the_same_limits(expert):
    """QA-001 follow-up: the API refuses what the web form refuses (unknown time zone, rate beyond cents), names the
    field, and saves nothing; a valid profile with 45.50 is confirmed."""
    from tests.test_journey import profile_body

    for bad, field in (({"timezone": "Mars/Olympus"}, "timezone"), ({"hourly_rate_expectation": "45.555"}, "hourly_rate_expectation")):
        r = expert.put("/api/v1/me/profile", json=profile_body(**bad))
        assert r.status_code == 422, r.text
        assert field in r.text
    assert expert.ok("GET", "/api/v1/me/profile")["profile_confirmed_at"] is None
    saved = expert.ok("PUT", "/api/v1/me/profile", json=profile_body(timezone=" europe/london ", hourly_rate_expectation="45.50"))
    assert saved["timezone"] == "Europe/London" and saved["profile_confirmed_at"]
