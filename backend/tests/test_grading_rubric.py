"""Rubric matching for AI-suggested written-answer grades, and usage logging for the grading capability.

Found by the live OpenRouter check: the model echoed guidance after criterion names ("Clarity: Plain explanation"),
exact matching scored those criteria as 0, and a correct answer failed."""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.integrations.ai.base import GradeResult
from app.integrations.ai.schemas import CriterionScore, GradeOutput
from app.modules.ai_usage.models import AiCall
from app.modules.assessments.grading import match_criteria, rubric_score
from tests.conftest import drain, decl
from tests.test_journey import profile_body

RUBRIC = [{"criterion": "Identifies shared mutable default", "weight": 2}, {"criterion": "Correct fix", "weight": 2},
          {"criterion": "Clarity", "weight": 1}]


def test_names_with_echoed_guidance_still_match():
    got = [{"criterion": "Identifies shared mutable default", "score": 95}, {"criterion": "Correct fix: None sentinel", "score": 90},
           {"criterion": "  clarity - Plain explanation", "score": 90}]
    assert match_criteria(RUBRIC, got) == [95, 90, 90]
    assert rubric_score(RUBRIC, got) == 92


def test_a_missing_or_different_criterion_is_never_counted_as_zero():
    got = [{"criterion": "Identifies shared mutable default", "score": 95}, {"criterion": "Correctness", "score": 90}]
    assert match_criteria(RUBRIC, got) == [95, None, None]
    assert rubric_score(RUBRIC, got) is None
    # A longer name that merely starts with a criterion name (no separator) does not match it.
    assert match_criteria([{"criterion": "Clarity"}], [{"criterion": "Clarity of structure", "score": 10}]) == [None]


WRITTEN = {"name": "Code review", "description": "Written", "skill_tags": ["Python"], "version": {
    "instructions": "One written answer.", "passing_score": 60, "max_attempts": 1, "validity_days": 30, "auto_decide": False,
    "questions": [{"id": "q1", "type": "long_text", "points": 3, "prompt": "What is wrong with a mutable default argument?",
                   "rubric": RUBRIC}]}}


def _submit_written(ops, expert):
    a = ops.ok("POST", "/api/v1/ops/assessments", 201, json=WRITTEN)["latest"]["id"]
    job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": "Reviewer", "summary": "s",
                                                         "skills": ["Python"], "assessment_version_ids": [a]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app_ = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", json={})
    att = expert.ok("POST", f"/api/v1/assessment-requirements/{app_['steps'][0]['requirement_id']}/start")
    expert.ok("POST", f"/api/v1/me/attempts/{att['id']}/submit", json={"declarations": decl(expert, att['id']), "answers": {"q1": "The default list is shared; use None."}})
    return att["id"]


def _fake(criteria):
    class Fake:
        name = "openrouter"

        def grade_answer(self, question, rubric, answer):
            return GradeResult(output=GradeOutput(criteria=[CriterionScore(criterion=n, score=s, evidence="") for n, s in criteria],
                                                  feedback="ok"), source="ai", model_id="anthropic/claude-haiku-5.5",
                               usage={"prompt_tokens": 700, "completion_tokens": 200, "cost_usd": 0.0002, "latency_ms": 1500})
    return Fake()


def test_grading_logs_usage_and_scores_echoed_names(ops, expert, monkeypatch):
    monkeypatch.setattr("app.modules.assessments.service.get_llm", lambda: _fake(
        [("Identifies shared mutable default", 95), ("Correct fix: None sentinel", 90), ("Clarity: Plain explanation", 90)]))
    aid = _submit_written(ops, expert)
    drain()
    att = ops.ok("GET", f"/api/v1/ops/attempts/{aid}")
    assert att["status"] == "auto_graded" and att["auto_score"] == 92
    with SessionLocal() as db:
        call = db.scalar(select(AiCall).where(AiCall.capability == "grading"))
        assert call.status == "ok" and call.model == "anthropic/claude-haiku-5.5" and call.prompt_version == "grade-v3"
        assert call.prompt_tokens == 700 and call.latency_ms == 1500


def test_incomplete_ai_grade_goes_to_a_person(ops, expert, monkeypatch):
    monkeypatch.setattr("app.modules.assessments.service.get_llm", lambda: _fake([("Identifies shared mutable default", 95)]))
    aid = _submit_written(ops, expert)
    drain()
    att = ops.ok("GET", f"/api/v1/ops/attempts/{aid}")
    assert att["status"] == "awaiting_review" and att["auto_score"] is None
    assert att["breakdown"][0]["earned"] is None
