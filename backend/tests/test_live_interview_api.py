"""Live AI interviews (experimental) on top of the PR 5 interview library: availability, the private room and token
lifecycle, the server deadline, the transcript-to-answers handover, evaluation, the human decision, the written
alternative and technical failure. Daily is replaced by a recording fake; nothing here calls a provider."""
from datetime import timedelta

import pytest

from app.core import clock
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.integrations.live.daily import DailyRoom
from app.modules.interviews import live
from app.modules.interviews.models import InterviewSession, LiveAgentHeartbeat, LiveInterviewRoom
from tests.test_interview_library import API, interview_body, publish_interview
from tests.test_workforce import ready_expert


class FakeDaily:
    def __init__(self):
        self.calls = []

    def create_room(self, name, expires_at):
        self.calls.append(("create_room", name, expires_at))
        return DailyRoom(name=name, url=f"https://aptura.daily.co/{name}", expires_at=expires_at)

    def create_token(self, room_name, **kw):
        self.calls.append(("create_token", room_name, kw))
        return f"token-{len(self.calls)}"

    def delete_room(self, name):
        self.calls.append(("delete_room", name))

    def set_room_expiry(self, name, expires_at):
        self.calls.append(("set_room_expiry", name, expires_at))

    def of(self, kind):
        return [c for c in self.calls if c[0] == kind]


@pytest.fixture
def daily(monkeypatch):
    fake = FakeDaily()
    monkeypatch.setattr(live, "get_daily", lambda: fake)
    return fake


def configure(monkeypatch, **overrides):
    s = get_settings().model_copy(update={"live_interview_enabled": True, "llm_provider": "openrouter",
                                          "openrouter_api_key": "x", "daily_api_key": "x", "deepgram_api_key": "x",
                                          **overrides})
    monkeypatch.setattr(live, "get_settings", lambda: s)
    if s.live_interview_transport == "daily" and s.daily_api_key:
        with SessionLocal() as db:  # an agent with free slots reported in
            db.merge(LiveAgentHeartbeat(agent_id="test-agent", seen_at=clock.now(), capacity=4, running=0))
            db.commit()


def live_version(ops, **kw):
    return publish_interview(ops, name=kw.pop("name", "Live reliability interview"), duration_minutes=10, format="live",
                             max_questions=2, interviewer_instructions="Calm, professional; probe for concrete steps.", **kw)


def segment(session_id, **seg):
    with SessionLocal() as db:
        live.save_segment(db, session_id, seg)
        db.commit()


def test_live_format_is_off_by_default_and_missing_keys_only_disable_it(ops, monkeypatch):
    v = live_version(ops)
    e, _ = ready_expert(ops, "off@test.dev", "Off Line")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    assert s["format"] == "live"
    state = e.ok("GET", f"{API}/me/interviews/{s['id']}/live")
    assert state["availability"]["available"] is False and "AI interview" in state["disclosure"]
    r = e.post(f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
    assert r.status_code == 409 and r.json()["error"]["code"] == "live_unavailable"
    configure(monkeypatch, daily_api_key=None)
    assert live.availability()["available"] is False


def test_live_format_needs_an_agent_with_a_free_slot(ops, monkeypatch, daily):
    configure(monkeypatch)
    with SessionLocal() as db:
        hb = db.get(LiveAgentHeartbeat, "test-agent")
        hb.capacity = 1
        db.commit()
    v = live_version(ops)
    a, _ = ready_expert(ops, "slot1@test.dev", "Slot One")
    b, _ = ready_expert(ops, "slot2@test.dev", "Slot Two")
    sa = a.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    sb = b.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    a.ok("POST", f"{API}/me/interviews/{sa['id']}/live/join", json={"consent": True})
    r = b.post(f"{API}/me/interviews/{sb['id']}/live/join", json={"consent": True})
    assert r.status_code == 409 and "busy" in r.json()["error"]["message"]
    a.ok("POST", f"{API}/me/interviews/{sa['id']}/live/join", json={"consent": True})  # rejoin never waits for a slot
    with SessionLocal() as db:
        db.get(LiveAgentHeartbeat, "test-agent").seen_at = clock.now() - timedelta(minutes=5)
        db.commit()
    r = b.post(f"{API}/me/interviews/{sb['id']}/live/join", json={"consent": True})
    assert r.status_code == 409 and "offline" in r.json()["error"]["message"]


def test_live_needs_a_duration_and_the_written_alternative(ops):
    body = interview_body(name="Untimed live")
    body["version"] |= {"format": "live"}
    d = ops.ok("POST", f"{API}/ops/interview-library", 201, json=body)
    assert any("needs a duration" in p for p in d["versions"][0]["publication_problems"])
    body["version"] |= {"duration_minutes": 10, "answer_formats": ["audio"]}
    assert ops.post(f"{API}/ops/interview-library", json=body).status_code == 422


def test_room_and_tokens_are_private_rejoin_keeps_the_deadline_and_other_accounts_are_refused(ops, monkeypatch, daily):
    configure(monkeypatch)
    v = live_version(ops)
    e, _ = ready_expert(ops, "live@test.dev", "Liv Ely")
    other, _ = ready_expert(ops, "other@test.dev", "Oth Er")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    assert e.post(f"{API}/me/interviews/{s['id']}/live/join", json={"consent": False}).status_code == 422
    t0 = clock.now()
    try:
        clock.set_now(t0)
        j1 = e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
        assert j1["room_url"].startswith("https://aptura.daily.co/iv-") and j1["transport"] == "daily"
        clock.set_now(t0 + timedelta(minutes=3))  # network drop, refresh, rejoin
        j2 = e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
        assert j2["deadline_at"] == j1["deadline_at"] and j2["room_url"] == j1["room_url"]
        assert len(daily.of("create_room")) == 1 and len(daily.of("create_token")) == 2
        _, room_name, exp = daily.of("create_room")[0]
        tok = daily.of("create_token")[0][2]
        assert tok["expires_at"] == exp and tok["eject_at_expiry"] is False  # the room's expiry ejects, so extensions work
        # another account can neither see nor join it
        assert other.get(f"{API}/me/interviews/{s['id']}/live").status_code == 404
        assert other.post(f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True}).status_code == 404
        # typed answers and written follow-ups are refused while the session runs live
        r = e.put(f"{API}/me/interviews/{s['id']}/answers/q1", json={"text": "typed instead"})
        assert r.status_code == 409 and r.json()["error"]["code"] == "live_interview"
        # an audited extension moves the room's expiry with the deadline
        ops.ok("POST", f"{API}/ops/interviews/{s['id']}/adjust", json={"extra_minutes": 5, "reason": "Approved adjustment"})
        assert daily.of("set_room_expiry")[0][2] == exp + 300
    finally:
        clock.set_now(None)


def test_transcript_becomes_answers_evaluation_sees_it_and_a_person_decides_a_reusable_pass(ops, monkeypatch, daily):
    configure(monkeypatch)
    v = live_version(ops)
    e, _ = ready_expert(ops, "pass@test.dev", "Pas Sing")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
    sid = s["id"]
    segment(sid, seq=1, speaker="interviewer", kind="intro", question_id="q1", text="Hello, I'm Aptura's AI interviewer. Design a retry policy...")
    segment(sid, seq=2, speaker="candidate", kind="answer", question_id="q1", text="Exponential backoff with jitter")
    segment(sid, seq=2, speaker="candidate", kind="answer", question_id="q1", text="Exponential backoff with jitter and a dead letter queue.")
    segment(sid, seq=3, speaker="interviewer", kind="followup", question_id="q1", text="How would you size the retry budget?")
    segment(sid, seq=4, speaker="candidate", kind="answer", question_id="q1", text="From the provider's rate limits.", uncertain=True, stt_confidence=0.61)
    state = e.ok("GET", f"{API}/me/interviews/{sid}/live")
    assert [x["seq"] for x in state["transcript"]] == [1, 2, 3, 4] and state["transcript"][1]["text"].endswith("queue.")
    got = e.ok("POST", f"{API}/me/interviews/{sid}/live/end")
    assert got["status"] == "submitted" and got["room"]["end_reason"] == "candidate_ended"
    assert daily.of("delete_room")
    ops_view = ops.ok("GET", f"{API}/ops/interviews/{sid}")
    a = ops_view["answers"]["q1"]
    assert a["transcript_source"] == "live" and a["uncertain"] is True
    assert a["text"] == "Exponential backoff with jitter and a dead letter queue.\nFrom the provider's rate limits."
    assert ops_view["timing"]["unanswered"] == ["q2"] and ops_view["live"]["uncertain_segments"] == 1
    evaluated = ops.ok("POST", f"{API}/ops/interviews/{sid}/evaluate")
    assert evaluated["status"] == "evaluated"  # fixture provider: no scores, a person scores manually
    ops.ok("POST", f"{API}/ops/interviews/{sid}/decide", json={"outcome": "passed", "reason": "Sound design."})
    item = next(i for i in e.ok("GET", f"{API}/me/interview-catalogue")["items"] if i["version_id"] == v["id"])
    assert item["passed_until"] and item["format"] == "live"  # the same reusable qualification as a written pass


def test_live_evaluation_payload_is_speaker_attributed_and_forbids_non_content_scoring(ops, monkeypatch, daily):
    from app.modules.interviews import service

    configure(monkeypatch)
    v = live_version(ops)
    e, _ = ready_expert(ops, "eval@test.dev", "Eva Luate")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
    segment(s["id"], seq=1, speaker="interviewer", kind="intro", question_id="q1", text="Design a retry policy.")
    segment(s["id"], seq=2, speaker="candidate", kind="answer", question_id="q1", text="Backoff, jitter, DLQ.", uncertain=True)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/end")
    seen = {}

    def fake_run(db, capability, version, system, user, *a, **kw):
        seen["user"] = user
        return None
    monkeypatch.setattr(service.ai_usage, "run", fake_run)
    ops.ok("POST", f"{API}/ops/interviews/{s['id']}/evaluate")
    assert "Candidate [uncertain transcription]: Backoff, jitter, DLQ." in seen["user"]
    assert "Interviewer: Design a retry policy." in seen["user"]
    assert "Never score or mention fluency" in seen["user"] and "accent" in seen["user"]


def test_server_deadline_finalises_closes_the_room_and_refuses_rejoin(ops, monkeypatch, daily):
    configure(monkeypatch)
    v = live_version(ops)
    e, _ = ready_expert(ops, "late@test.dev", "La Te")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    t0 = clock.now()
    try:
        clock.set_now(t0)
        e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
        segment(s["id"], seq=2, speaker="candidate", kind="answer", question_id="q1", text="Saved before the deadline.")
        clock.set_now(t0 + timedelta(minutes=11))
        got = e.ok("GET", f"{API}/me/interviews/{s['id']}")
        assert got["status"] == "submitted" and got["answers"]["q1"]["text"] == "Saved before the deadline."
        assert daily.of("delete_room")
        r = e.post(f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
        assert r.status_code == 409
    finally:
        clock.set_now(None)


def test_technical_failure_is_flagged_never_failed_and_ops_can_void_it(ops, monkeypatch, daily):
    configure(monkeypatch)
    v = live_version(ops)
    e, _ = ready_expert(ops, "tech@test.dev", "Tech Nical")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
    with SessionLocal() as db:
        row = db.get(InterviewSession, s["id"])
        live.finalise(db, row, "provider_failure", telemetry={"errors": [{"service": "tts"}]})
        db.commit()
    got = ops.ok("GET", f"{API}/ops/interviews/{s['id']}")
    assert got["status"] == "submitted" and got["outcome"] is None and got["timing"]["technical_failure"] is True
    ops.ok("POST", f"{API}/ops/interviews/{s['id']}/void", json={"reason": "Speech provider outage"})
    s2 = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    assert s2["id"] != s["id"]
    item = next(i for i in e.ok("GET", f"{API}/me/interview-catalogue")["items"] if i["version_id"] == v["id"])
    assert item["attempts_used"] == 1  # the voided attempt does not count


def test_sweeper_closes_rooms_whose_agent_stopped(ops, monkeypatch, daily):
    configure(monkeypatch)
    v = live_version(ops)
    e, _ = ready_expert(ops, "sweep@test.dev", "Swee Per")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
    with SessionLocal() as db:
        room = db.query(LiveInterviewRoom).filter_by(session_id=s["id"]).one()
        room.status, room.lease_until = "active", clock.now() - timedelta(minutes=5)
        db.commit()
        assert live.sweep(db) == 1
        db.commit()
    got = ops.ok("GET", f"{API}/ops/interviews/{s['id']}")
    assert got["live"]["room"]["end_reason"] == "agent_lost" and got["timing"]["technical_failure"] is True


def test_written_alternative_uses_the_same_version_and_blocks_the_live_call(ops, monkeypatch, daily):
    configure(monkeypatch)
    v = live_version(ops)
    e, _ = ready_expert(ops, "written@test.dev", "Writ Ten")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    got = e.ok("POST", f"{API}/me/interviews/{s['id']}/written")
    assert got["mode"] == "written"
    assert e.post(f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True}).status_code == 409
    e.ok("POST", f"{API}/me/interviews/{s['id']}/start")
    e.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/q1", json={"text": "Exponential backoff with jitter."})
    assert e.ok("POST", f"{API}/me/interviews/{s['id']}/submit")["status"] == "submitted"


def test_fixture_transport_runs_a_labelled_scripted_interview_without_providers(ops, monkeypatch):
    configure(monkeypatch, live_interview_transport="fixture", daily_api_key=None, deepgram_api_key=None,
              llm_provider=None, openrouter_api_key=None)
    v = live_version(ops)
    e, _ = ready_expert(ops, "fixture@test.dev", "Fix Ture")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    t0 = clock.now()
    try:
        clock.set_now(t0)
        j = e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
        assert j["transport"] == "fixture" and j["room_url"].startswith("fixture://")
        clock.set_now(t0 + timedelta(seconds=live.FIXTURE_STEP_SECONDS + 1))
        assert len(e.ok("GET", f"{API}/me/interviews/{s['id']}/live")["transcript"]) == 2
        clock.set_now(t0 + timedelta(minutes=2))
        state = e.ok("GET", f"{API}/me/interviews/{s['id']}/live")
        assert state["status"] == "submitted" and state["transcript"][-1]["kind"] == "close"
        assert all(x["text"].startswith("[Fixture") for x in state["transcript"])
    finally:
        clock.set_now(None)


def test_agent_claims_each_room_once_syncs_extensions_and_finalises(ops, monkeypatch, daily):
    import asyncio

    from live_agent import rooms

    configure(monkeypatch)
    v = live_version(ops)
    e, _ = ready_expert(ops, "agent@test.dev", "Agent Room")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
    first, second = rooms.claim(2), rooms.claim(2)
    assert len(first) == 1 and second == []  # one room, one agent, even with two agents polling
    before = rooms.renew(first)[first[0]][0]
    ops.ok("POST", f"{API}/ops/interviews/{s['id']}/adjust", json={"extra_minutes": 5, "reason": "Approved adjustment"})
    deadline, stop = rooms.renew(first)[first[0]]
    assert deadline - before == 300 and stop is None
    with SessionLocal() as db:
        plan = rooms.plan_from(live.plan_for(db, db.get(InterviewSession, s["id"])))
    assert [q.id for q in plan.questions] == ["q1", "q2"] and plan.max_questions == 2
    assert "Hidden rubric" not in str(plan) and "Look for backoff" not in str(plan)
    rec = rooms.DbRecorder(first[0], s["id"], "anthropic/claude-haiku-5.5")
    asyncio.run(rec.event("candidate_joined", {"reconnect": False}))
    asyncio.run(rec.segment({"seq": 1, "speaker": "candidate", "kind": "answer", "question_id": "q1", "text": "Backoff."}))
    asyncio.run(rec.finish("completed", {"llm_tokens": {"prompt": 10, "completion": 5, "total": 15, "calls": 1}}))
    got = ops.ok("GET", f"{API}/ops/interviews/{s['id']}")
    assert got["status"] == "submitted" and got["answers"]["q1"]["text"] == "Backoff."
    assert got["live"]["room"]["end_reason"] == "completed" and got["live"]["room"]["telemetry"]["llm_tokens"]["total"] == 15
    usage = ops.ok("GET", f"{API}/ops/ai-usage") if ops.get(f"{API}/ops/ai-usage").status_code == 200 else None
    if usage is not None:
        assert "live_interview" in str(usage)
