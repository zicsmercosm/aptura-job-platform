"""Interview evaluation v2: question-by-question analysis, evidence-backed strengths and knowledge gaps, follow-ups tied
to a question, and the guard that keeps the advisory output about answer content only (never voice, accent, emotion,
personality, eye contact or nervousness). The expert never sees any of it; a person decides."""
import json

from app.integrations.ai.base import StructuredResult
from app.modules.interviews import service
from app.modules.interviews.service import (REMOVED, DimensionScore, FollowUp, InterviewEvaluation, KnowledgeGap,
                                            QuestionAnalysis, Strength)
from tests.test_interviews import API, setup
from tests.test_live_interview_api import configure, daily, live_version, segment  # noqa: F401 (fixture)
from tests.test_workforce import ready_expert

Q1 = "I would key each event with an idempotency key and keep a processed table so replays are ignored."
Q2 = "I ran EXPLAIN ANALYZE, saw a sequential scan and added a composite index on customer and date."


def fake_llm(monkeypatch, output: InterviewEvaluation, seen: dict | None = None):
    class Fake:
        name = "openrouter"

        def structured(self, capability, system, user, tool, schema):
            if seen is not None:
                seen.update(system=system, user=user, schema=schema)
            return StructuredResult(output=output, source="ai", model_id="anthropic/claude-haiku-5.5",
                                    usage={"prompt_tokens": 900, "completion_tokens": 300, "cost_usd": 0.0003, "latency_ms": 900})

    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: Fake())


def submitted_written(ops):
    e, s = setup(ops)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/start")
    e.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/q1", json={"text": Q1})
    e.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/q2", json={"text": Q2})
    e.ok("POST", f"{API}/me/interviews/{s['id']}/submit")
    return e, s


def test_per_question_analysis_checks_quotes_against_that_questions_answer(ops, monkeypatch):
    e, s = submitted_written(ops)
    seen = {}
    fake_llm(monkeypatch, InterviewEvaluation(
        dimensions=[DimensionScore(dimension="technical_accuracy", score=4, evidence=["composite index"])],
        summary="Specific, correct answers to both questions.",
        per_question=[
            # "composite index" is in q2's answer, not q1's: a quote counts only for the question it came from.
            QuestionAnalysis(question_id="q1", answered=True, key_points=["Idempotency keys", "Processed-events table"],
                             evidence=["keep a processed table", "composite index"], not_covered=["Window or TTL for the table"]),
            QuestionAnalysis(question_id="q1", answered=True, key_points=["duplicate entry"]),  # second entry for q1
            QuestionAnalysis(question_id="q9", answered=True, key_points=["no such question"]),
            QuestionAnalysis(question_id="q2", answered=True, key_points=["Read the plan"], evidence=["EXPLAIN ANALYZE"]),
        ]), seen)
    ev = ops.ok("POST", f"{API}/ops/interviews/{s['id']}/evaluate")["evaluation"]
    assert seen["schema"] is InterviewEvaluation and "per_question" in seen["system"]
    assert ev["prompt_version"] == "interview-eval-v2"
    by_q = {x["question_id"]: x for x in ev["per_question"]}
    assert list(by_q) == ["q1", "q2"]
    assert by_q["q1"]["evidence"] == ["keep a processed table"] and by_q["q1"]["key_points"][0] == "Idempotency keys"
    assert by_q["q1"]["not_covered"] == ["Window or TTL for the table"]
    assert by_q["q2"]["evidence"] == ["EXPLAIN ANALYZE"]
    assert ev["dropped_unverified_evidence"] == 1 and ev["dropped_unsupported_items"] == 2
    assert "evaluation" not in json.dumps(e.ok("GET", f"{API}/me/interviews/{s['id']}"))
    assert "per_question" not in json.dumps(e.ok("GET", f"{API}/me/interviews/{s['id']}"))


def test_strengths_and_gaps_need_evidence_and_follow_ups_point_at_a_question(ops, monkeypatch):
    _, s = submitted_written(ops)
    fake_llm(monkeypatch, InterviewEvaluation(
        dimensions=[DimensionScore(dimension="relevance", score=4)],
        strengths=[Strength(question_id="q1", point="Knows idempotent consumers", evidence=["idempotency key"]),
                   Strength(question_id="q2", point="Unquoted praise", evidence=["words the candidate never said"]),
                   Strength(question_id="q2", point="No evidence at all")],
        knowledge_gaps=[KnowledgeGap(question_id="q1", point="Didn't say how long processed ids are kept"),
                        KnowledgeGap(question_id="q2", point="Claims a wrong fix", kind="incorrect", evidence=["invented"]),
                        KnowledgeGap(question_id="q2", point="Index choice may not fit range filters", kind="incorrect",
                                     evidence=["composite index on customer and date"]),
                        KnowledgeGap(question_id="q7", point="Unknown question")],
        follow_up_questions=[FollowUp(question="How long would you keep processed event ids?", question_id="q1",
                                      probes="Retention of the dedup table"),
                             FollowUp(question="What else would you check?", question_id="q42"),
                             FollowUp(question="Anything else to add?")]))
    ev = ops.ok("POST", f"{API}/ops/interviews/{s['id']}/evaluate")["evaluation"]
    assert ev["strengths"] == [{"question_id": "q1", "point": "Knows idempotent consumers", "evidence": ["idempotency key"]}]
    # "Not demonstrated" describes an absence and needs no quote; calling something wrong needs the wrong words.
    assert [(g["question_id"], g["kind"]) for g in ev["knowledge_gaps"]] == [("q1", "not_demonstrated"), ("q2", "incorrect")]
    assert ev["knowledge_gaps"][1]["evidence"] == ["composite index on customer and date"]
    assert ev["follow_up_questions"][0] == {"question": "How long would you keep processed event ids?", "question_id": "q1",
                                            "probes": "Retention of the dedup table"}
    # Round 4: a follow-up with an unknown or missing question is not shown with a blank link; it is dropped and counted.
    assert len(ev["follow_up_questions"]) == 1
    # two unquoted strengths, the unquoted 'incorrect' gap, the unknown-question gap, two unbound follow-ups
    assert ev["dropped_unsupported_items"] == 6


def test_text_about_the_person_rather_than_the_answer_is_removed(ops, monkeypatch):
    _, s = submitted_written(ops)
    fake_llm(monkeypatch, InterviewEvaluation(
        dimensions=[DimensionScore(dimension="communication_clarity", score=3, rationale="Spoke with a strong accent but clear."),
                    DimensionScore(dimension="technical_accuracy", score=4, rationale="Correct use of confidence intervals.")],
        summary="Seemed nervous at first.",
        per_question=[QuestionAnalysis(question_id="q1", answered=True,
                                       key_points=["Idempotency keys", "Answered confidently"], not_covered=["Eye contact was limited"])],
        strengths=[Strength(question_id="q1", point="Calm personality", evidence=["idempotency key"])],
        knowledge_gaps=[KnowledgeGap(question_id="q2", point="Emotional when asked about the query")],
        follow_up_questions=[FollowUp(question="Ask about their facial reaction to failure", question_id="q2")]))
    ev = ops.ok("POST", f"{API}/ops/interviews/{s['id']}/evaluate")["evaluation"]
    assert ev["dimensions"][0]["rationale"] == REMOVED and ev["summary"] == REMOVED
    assert ev["dimensions"][1]["rationale"] == "Correct use of confidence intervals."  # a job term is not a trait
    assert ev["per_question"][0]["key_points"] == ["Idempotency keys"] and ev["per_question"][0]["not_covered"] == []
    assert ev["strengths"] == [] and ev["knowledge_gaps"] == [] and ev["follow_up_questions"] == []
    assert ev["removed_non_job_text"] == 7
    blob = json.dumps(ev).lower()
    for word in ("accent", "nervous", "confidently", "eye contact", "personality", "emotional", "facial"):
        assert word not in blob


def test_live_analysis_quotes_only_the_candidates_words(ops, monkeypatch, daily):
    configure(monkeypatch)
    v = live_version(ops)
    e, _ = ready_expert(ops, "analysis@test.dev", "Ana Lysis")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
    segment(s["id"], seq=1, speaker="interviewer", kind="intro", question_id="q1", text="Design a retry policy for a flaky API.")
    segment(s["id"], seq=2, speaker="candidate", kind="answer", question_id="q1", text="Exponential backoff with jitter and a dead letter queue.")
    segment(s["id"], seq=3, speaker="interviewer", kind="followup", question_id="q1", text="How would you size the retry budget?")
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/end")
    fake_llm(monkeypatch, InterviewEvaluation(
        dimensions=[DimensionScore(dimension="depth_of_reasoning", score=3)],
        per_question=[QuestionAnalysis(question_id="q1", answered=True, key_points=["Backoff with jitter"],
                                       evidence=["backoff with jitter", "size the retry budget"],
                                       not_covered=["Retry budget sizing (asked as a follow-up, not answered)"])],
        strengths=[Strength(question_id="q1", point="Handles poison messages", evidence=["a dead letter queue"])],
        knowledge_gaps=[KnowledgeGap(question_id="q1", point="Interviewer words are not candidate evidence", kind="incorrect",
                                     evidence=["How would you size the retry budget?"])]))
    ev = ops.ok("POST", f"{API}/ops/interviews/{s['id']}/evaluate")["evaluation"]
    q1 = ev["per_question"][0]
    assert q1["evidence"] == ["backoff with jitter"]  # the interviewer's follow-up is not the candidate's evidence
    assert ev["strengths"][0]["evidence"] == ["a dead letter queue"] and ev["knowledge_gaps"] == []
    assert ev["unscored_questions"] == ["q2"]  # never reached: no analysis invented for it
    assert all(x["question_id"] != "q2" for x in ev["per_question"])


def test_prompt_keeps_the_no_person_scoring_rules():
    for term in ("accent", "eye contact", "facial expression", "personality", "emotion", "nervousness"):
        assert term in service.SYSTEM
    assert "not the same as not knowing it" in service.SYSTEM


def test_round1_over_long_advice_is_cut_not_rejected_and_covers_follow_up_questions():
    # 20 main questions plus 5 adaptive follow-ups must all fit; extra items and over-long text are cut, so one
    # verbose strength can't throw away the dimension scores (the request schema carries no length bounds).
    from app.integrations.ai.structured import strict_schema

    raw = {"dimensions": [{"dimension": "relevance", "score": 4, "evidence": [], "rationale": ""}], "summary": "",
           "per_question": [{"question_id": f"q{i}", "answered": True, "key_points": ["k"] * 9, "evidence": [],
                             "not_covered": []} for i in range(25)],
           "strengths": [{"question_id": "q1", "point": "p" * 900, "evidence": ["e"] * 5}] * 8,
           "knowledge_gaps": [], "follow_up_questions": [{"question": "f", "question_id": None, "probes": ""}] * 6}
    out = InterviewEvaluation.model_validate(raw)
    assert len(out.per_question) == 25 and len(out.per_question[0].key_points) == 4
    assert len(out.strengths) == 5 and len(out.strengths[0].point) == 300 and len(out.strengths[0].evidence) == 2
    assert len(out.follow_up_questions) == 3
    assert "maxItems" not in json.dumps(strict_schema(InterviewEvaluation))


def test_round1_technical_terms_are_not_mistaken_for_remarks_about_the_person():
    keep = ["Correctly explains voice activity detection before the turn ends.", "Correctly explains voice synthesis.",
            "Compares voice cloning safeguards.", "Uses passive voice in the spec review.",
            "Knows emotion recognition models need consent.", "Mentions accented characters in the tokenizer.",
            "Designs a fluent API for the forecast builder.", "Correct use of confidence intervals.",
            "Explains accent detection in the speech pipeline.", "Explains how voice is synthesized from text."]
    drop = ["Has a strong accent.", "Her voice was shaky.", "The voice sounded tense.", "Speaks in a calm voice.", "Seemed nervous at first.", "Answered confidently.",
            "Pleasant personality.", "Kept good eye contact.", "Spoke fluently."]
    for t in keep:
        assert service._clean(t) == (t, False), t
    for t in drop:
        assert service._clean(t) == (REMOVED, True), t


def test_round2_an_analysis_too_long_for_one_response_keeps_the_scores(ops, monkeypatch):
    from app.integrations.ai.base import AIOutputError, AIOutputTruncated, AITransientError
    from app.modules.interviews.service import ScoresOnly

    _, s = submitted_written(ops)
    calls = []

    class Fake:
        name = "openrouter"

        def structured(self, capability, system, user, tool, schema):
            calls.append(schema)
            if schema is InterviewEvaluation:
                raise AIOutputTruncated("Output truncated at 4096 tokens", {"completion_tokens": 4096})
            assert "return only the dimensions and the summary" in system
            return StructuredResult(output=ScoresOnly(dimensions=[DimensionScore(dimension="relevance", score=4, evidence=["EXPLAIN ANALYZE"])],
                                                      summary="Relevant answers."), source="ai", model_id="m", usage={})

    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: Fake())
    ev = ops.ok("POST", f"{API}/ops/interviews/{s['id']}/evaluate")["evaluation"]
    assert calls == [InterviewEvaluation, ScoresOnly]
    assert ev["source"] == "ai" and ev["dimensions"][0]["score"] == 4 and ev["dimensions"][0]["evidence"] == ["EXPLAIN ANALYZE"]
    assert ev["per_question"] == [] and ev["strengths"] == [] and "only the scores were kept" in ev["analysis_omitted"]

    # Any other output error (invalid JSON, wrong shape) says nothing about size: no second request, the usual 502.
    calls.clear()

    class Garbled:
        name = "openrouter"

        def structured(self, capability, system, user, tool, schema):
            calls.append(schema)
            raise AIOutputError("invalid JSON")

    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: Garbled())
    assert ops.post(f"{API}/ops/interviews/{s['id']}/evaluate").status_code == 502
    assert calls == [InterviewEvaluation]

    # Any other provider failure is still the usual 502, and nothing is saved.
    class Down:
        name = "openrouter"

        def structured(self, *a):
            raise AITransientError("timeout")

    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: Down())
    r = ops.post(f"{API}/ops/interviews/{s['id']}/evaluate")
    assert r.status_code == 502 and r.json()["error"]["code"] == "ai_unavailable"
    assert ops.ok("GET", f"{API}/ops/interviews/{s['id']}")["evaluation"]["dimensions"][0]["score"] == 4


def test_round2_stray_entries_never_push_a_real_question_out_of_the_analysis():
    # Six unknown entries before 25 real ones: the filter runs before the cap, so all 25 real questions stay.
    from app.modules.interviews.service import _analysis

    junk = [QuestionAnalysis(question_id=f"x{i}", answered=True) for i in range(6)]
    real = [QuestionAnalysis(question_id=f"q{i}", answered=True, key_points=["k"]) for i in range(25)]
    out = InterviewEvaluation(dimensions=[DimensionScore(dimension="relevance", score=3)], per_question=junk + real + real[:2])
    res = _analysis(out, [{"question_id": f"q{i}", "answer": "a", "candidate_text": "a"} for i in range(25)])
    assert [x["question_id"] for x in res["per_question"]] == [f"q{i}" for i in range(25)]
    assert res["dropped"]["unsupported_items"] == 8


def test_round6_a_malformed_advisory_entry_never_costs_the_scores(ops, monkeypatch):
    """A gap with an unknown kind (or any malformed advisory entry) used to fail validation of the whole response, so
    valid scores were lost. Now the entry is dropped and counted; the scores and the valid advice are kept."""
    from app.integrations.ai.base import AIOutputError

    _, s = submitted_written(ops)
    raw = {"dimensions": [{"dimension": "relevance", "score": 4, "evidence": ["EXPLAIN ANALYZE"], "rationale": "Relevant."}],
           "summary": "Relevant answers.",
           "per_question": [{"question_id": "q1", "answered": True}, {"answered": "maybe?"}],
           "strengths": [{"question_id": "q1", "point": "Knows idempotent consumers", "evidence": ["idempotency key"]}],
           "knowledge_gaps": [{"question_id": "q1", "point": "Retention not covered", "kind": "partially_correct"},
                              {"question_id": "q1", "point": "Didn't say how long processed ids are kept"}],
           "follow_up_questions": "not a list"}
    raw_null = {**raw, "per_question": None}

    class Fake:
        name = "openrouter"

        def structured(self, capability, system, user, tool, schema):
            try:
                out = schema.model_validate(raw)
            except Exception as exc:  # what the providers do with a schema failure
                raise AIOutputError(f"invalid output: {exc}") from None
            return StructuredResult(output=out, source="ai", model_id="m", usage={})

    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: Fake())
    ev = ops.ok("POST", f"{API}/ops/interviews/{s['id']}/evaluate")["evaluation"]
    assert ev["source"] == "ai" and ev["dimensions"][0]["score"] == 4
    assert [g["point"] for g in ev["knowledge_gaps"]] == ["Didn't say how long processed ids are kept"]
    assert [x["question_id"] for x in ev["per_question"]] == ["q1"]
    assert ev["strengths"][0]["point"] == "Knows idempotent consumers" and ev["follow_up_questions"] == []
    assert ev["dropped_unsupported_items"] == 3  # the unknown gap kind, the malformed per-question entry, the non-list

    # Round 7: an explicit null is dropped and counted too, not a validation failure.
    raw.clear()
    raw.update(raw_null)
    ev = ops.ok("POST", f"{API}/ops/interviews/{s['id']}/evaluate")["evaluation"]
    assert ev["dimensions"][0]["score"] == 4 and ev["per_question"] == []
    assert ev["dropped_unsupported_items"] == 3  # the unknown gap kind, the null per_question, the non-list
