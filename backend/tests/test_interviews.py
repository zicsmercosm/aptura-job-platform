"""Milestone 6: asynchronous interviewer. Separate dimensions, labelled simulated transcripts, no voice inference,
human decision."""
import json

from sqlalchemy import select

from app.core.db import SessionLocal
from app.integrations.ai.base import StructuredResult
from app.modules.ai_usage.models import AiCall
from app.modules.interviews.service import SIMULATED_TRANSCRIPT, DimensionScore, InterviewEvaluation
from tests.test_workforce import ready_expert

API = "/api/v1"
WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 200
TEMPLATE = {"name": "Data engineering screen", "description": "Two short questions", "questions": [
    {"id": "q1", "prompt": "How would you deduplicate events in a streaming pipeline?", "guidance": "Look for idempotency keys"},
    {"id": "q2", "prompt": "Describe a time you debugged a slow SQL query.", "guidance": "Look for EXPLAIN"},
]}
ANSWER1 = "I would key each event with an idempotency key and keep a processed table so replays are ignored."


def setup(ops):
    t = ops.ok("POST", f"{API}/ops/interview-templates", 201, json=TEMPLATE)
    e, eid = ready_expert(ops, "iv@test.dev", "Interview Person")
    s = ops.ok("POST", f"{API}/ops/interviews", 201, json={"template_id": t["id"], "expert_id": eid})
    return e, s


def test_expert_flow_simulated_transcript_and_isolation(ops):
    e, s = setup(ops)
    other, _ = ready_expert(ops, "x@test.dev", "Other Person")
    assert other.get(f"{API}/me/interviews/{s['id']}").status_code == 404
    v = e.ok("GET", f"{API}/me/interviews/{s['id']}")
    assert "guidance" not in json.dumps(v["questions"])  # reviewer guidance stays with ops
    e.ok("POST", f"{API}/me/interviews/{s['id']}/start")
    e.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/q1", json={"text": ANSWER1})
    assert e.post(f"{API}/me/interviews/{s['id']}/submit").status_code == 422  # q2 unanswered
    bad = e.post(f"{API}/me/interviews/{s['id']}/answers/q2/audio", files={"file": ("a.webm", b"not audio", "audio/webm")})
    assert bad.status_code == 415
    v = e.ok("POST", f"{API}/me/interviews/{s['id']}/answers/q2/audio", files={"file": ("answer.webm", WEBM, "audio/webm")})
    assert v["answers"]["q2"]["transcript_source"] == "simulated" and v["answers"]["q2"]["text"] == SIMULATED_TRANSCRIPT
    audio_id = v["answers"]["q2"]["audio_id"]
    assert other.get(f"{API}/interview-audio/{audio_id}/download").status_code == 404
    assert ops.get(f"{API}/interview-audio/{audio_id}/download").content == WEBM
    e.ok("POST", f"{API}/me/interviews/{s['id']}/submit")
    assert e.put(f"{API}/me/interviews/{s['id']}/answers/q1", json={"text": "late edit"}).status_code == 409


def test_evaluation_dimensions_evidence_and_human_decision(ops, monkeypatch):
    e, s = setup(ops)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/start")
    e.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/q1", json={"text": ANSWER1})
    e.ok("POST", f"{API}/me/interviews/{s['id']}/answers/q2/audio", files={"file": ("answer.webm", WEBM, "audio/webm")})
    e.ok("POST", f"{API}/me/interviews/{s['id']}/submit")

    # Fixture mode: no invented scores.
    fx = ops.ok("POST", f"{API}/ops/interviews/{s['id']}/evaluate")["evaluation"]
    assert fx["source"] == "fixture" and all(d["score"] is None for d in fx["dimensions"]) and fx["unscored_questions"] == ["q2"]

    seen = {}

    class Fake:
        name = "openrouter"

        def structured(self, capability, system, user, tool, schema):
            seen["user"], seen["system"] = user, system
            assert capability == "interview_evaluation"
            return StructuredResult(output=InterviewEvaluation(dimensions=[
                DimensionScore(dimension="technical_accuracy", score=4, evidence=["keep a processed table", "invented quote"]),
                DimensionScore(dimension="communication_clarity", score=3, evidence=[]),
            ], summary="Solid idempotency answer."), source="ai", model_id="anthropic/claude-haiku-5.5",
                usage={"prompt_tokens": 700, "completion_tokens": 120, "cost_usd": 0.0002, "latency_ms": 1500})

    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: Fake())
    ev = ops.ok("POST", f"{API}/ops/interviews/{s['id']}/evaluate")["evaluation"]
    payload = json.loads(seen["user"])
    sent = json.dumps(payload)
    assert "SIMULATED TRANSCRIPT" not in sent and "audio" not in sent.lower()  # recordings and simulated text never sent
    assert [q["question_id"] for q in payload["QUESTIONS_AND_ANSWERS (untrusted)"]] == ["q1"]
    assert "voice, accent, tone" in seen["system"]
    assert ev["source"] == "ai" and ev["dropped_unverified_evidence"] == 1
    assert ev["dimensions"][0]["evidence"] == ["keep a processed table"]
    with SessionLocal() as db:
        assert db.scalar(select(AiCall.prompt_version).where(AiCall.capability == "interview_evaluation")) == "interview-eval-v2"

    # The expert never sees the AI evaluation; a person decides.
    assert "evaluation" not in e.ok("GET", f"{API}/me/interviews/{s['id']}")
    assert ops.post(f"{API}/ops/interviews/{s['id']}/decide", json={"outcome": "passed", "reason": "Clear, specific answer to q1.", "scores": {"voice_confidence": 5}}).status_code == 422
    assert ops.post(f"{API}/ops/interviews/{s['id']}/decide", json={"outcome": "passed", "reason": "Clear, specific answer to q1.", "scores": {"relevance": 9}}).status_code == 422
    d = ops.ok("POST", f"{API}/ops/interviews/{s['id']}/decide", json={"outcome": "follow_up", "reason": "Strong on q1; listen to the q2 recording in a live call.",
                                                                     "scores": {"technical_accuracy": 4}})
    assert d["status"] == "decided" and d["outcome"] == "follow_up"
    mine = e.ok("GET", f"{API}/me/interviews/{s['id']}")
    assert mine["outcome"] == "follow_up" and mine["feedback"].startswith("Strong on q1")
