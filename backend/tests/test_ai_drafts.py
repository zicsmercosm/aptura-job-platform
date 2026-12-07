"""PR #5: AI drafts for job descriptions and interviews, ops assistant context, and capability registration."""
import re
from pathlib import Path

from app.core.config import LLM_CAPABILITIES
from app.integrations.ai.base import StructuredResult
from app.modules.interviews.library import InterviewDraft
from app.modules.jobs.drafting import JdDraft

API = "/api/v1"


class FakeLLM:
    name = "openrouter"

    def __init__(self, out):
        self.out = out

    def structured(self, capability, system, user, tool, schema):
        assert capability in LLM_CAPABILITIES
        return StructuredResult(output=self.out, source="ai", model_id="anthropic/claude-haiku-5.5", usage={})


def test_every_llm_capability_used_in_code_is_configurable():
    root = Path(__file__).resolve().parents[1] / "app"
    used = set()
    for f in root.rglob("*.py"):
        used |= set(re.findall(r'ai_usage\.run\(\s*db,\s*"([a-z_]+)"', f.read_text()))
    assert used and used <= set(LLM_CAPABILITIES), used - set(LLM_CAPABILITIES)


def test_jd_draft_needs_human_review_before_publishing(ops, monkeypatch):
    out = ops.ok("POST", f"{API}/ops/jobs/draft-description", json={"title": "Legal reviewer", "skills": ["Contract law"], "pay_min": 40, "pay_max": 55})
    assert out["provider"] == "fixture" and out["details"]["ai_assisted"] and not out["details"]["human_reviewed"]
    assert "confirmed in your offer" in out["details"]["compensation_note"]

    fake = FakeLLM(JdDraft(overview="Review contracts for AI training data.", responsibilities=["Review outputs"]))
    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: fake)
    out = ops.ok("POST", f"{API}/ops/jobs/draft-description", json={"title": "Legal reviewer"})
    assert out["provider"] == "ai" and out["details"]["compensation_note"] == ""  # no invented pay

    job = ops.ok("POST", f"{API}/ops/jobs", 201, json={"job_type": "evergreen", "title": "Legal reviewer", "details": out["details"]})
    r = ops.post(f"{API}/ops/jobs/{job['id']}/publish")
    assert r.status_code == 409 and r.json()["error"]["code"] == "ai_draft_unreviewed"
    ops.ok("PUT", f"{API}/ops/jobs/{job['id']}", json={"job_type": "evergreen", "title": "Legal reviewer",
                                                         "details": out["details"] | {"human_reviewed": True}})
    assert ops.ok("POST", f"{API}/ops/jobs/{job['id']}/publish")["status"] == "published"


def test_interview_draft_drops_off_competency_and_protected_questions(ops, monkeypatch):
    out = ops.ok("POST", f"{API}/ops/interview-library/draft", json={"name": "Contract review", "competencies": ["Legal analysis"]})
    assert out["provider"] == "fixture" and len(out["version"]["questions"]) >= 3

    draft = InterviewDraft(instructions="Answer briefly.", questions=[
        {"id": "q1", "prompt": "Walk through how you would review an indemnity clause.", "competency": "Legal analysis", "reviewer_guidance": "Scope, caps"},
        {"id": "q2", "prompt": "How old were you when you qualified as a lawyer?", "competency": "Legal analysis"},
        {"id": "q3", "prompt": "What is your favourite sport?", "competency": "Teamwork"},
    ], rubric=[{"criterion": "Accuracy", "competency": "Legal analysis"}, {"criterion": "Clarity"}])
    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: FakeLLM(draft))
    out = ops.ok("POST", f"{API}/ops/interview-library/draft", json={"name": "Contract review", "competencies": ["Legal analysis"]})
    assert [q["id"] for q in out["version"]["questions"]] == ["q1"]
    assert {d["reason"] for d in out["dropped"]} == {"touches a protected characteristic", "not tied to a listed competency"}
    # The draft is valid input for the builder.
    ops.ok("POST", f"{API}/ops/interview-library", 201, json={"name": "Contract review", "competencies": ["Legal analysis"],
                                                              "version": out["version"]})


def test_ops_assistant_subjects_and_page_context(ops):
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Clinical notes review", "capacity": 3})
    opts = ops.ok("GET", f"{API}/ops/assistant/subjects", params={"type": "project", "q": "clinical"})
    assert opts == [{"id": p["id"], "label": "Clinical notes review", "detail": p["status"]}]
    assert ops.get(f"{API}/ops/assistant/subjects", params={"type": "expert"}).status_code == 422
    out = ops.ok("POST", f"{API}/ops/assistant", json={"message": "What is this page for?", "page": "integrity",
                                                       "subject_type": "project", "subject_id": p["id"]})
    assert out["links"][0]["href"] == "/ops/integrity" and out["escalation"]


def test_oversized_ai_drafts_are_cut_not_rejected():
    """The request schema can't carry length bounds, so a live model may overrun them. Drafts a person reviews are cut
    to size instead of failing the whole request; the guard keeps its verdict even with a long reason."""
    from app.modules.assistant.restricted import GuardVerdict

    q = {"id": "Question 1!", "prompt": "Describe how you escalate an unsafe triage answer.", "type": "scenario",
         "competency": "Clinical safety", "reviewer_guidance": "g" * 3000}
    d = InterviewDraft.model_validate({"instructions": "i" * 5000, "questions": [q] * 12,
                                       "rubric": [{"criterion": "Safety", "competency": None, "description": "", "weight": 2}] * 9,
                                       "example_questions": ["e" * 900] * 6})
    assert len(d.instructions) == 2000 and len(d.questions) == 8 and d.questions[0].id == "question_1"
    assert len(d.questions[0].reviewer_guidance) == 1500 and len(d.rubric) == 6
    assert len(d.example_questions) == 3 and len(d.example_questions[0]) == 500
    jd = JdDraft.model_validate({"overview": "o" * 4000, "responsibilities": ["r" * 900] * 20})
    assert len(jd.overview) == 1500 and len(jd.responsibilities) == 8 and len(jd.responsibilities[0]) == 300
    assert GuardVerdict.model_validate({"verdict": "unsafe", "reason": "x" * 2000}).verdict == "unsafe"
