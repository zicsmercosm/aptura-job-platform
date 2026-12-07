"""Live AI interviews (experimental) on top of the PR 5 interview library: availability, the private room and token
lifecycle, the server deadline, the transcript-to-answers handover, evaluation, the human decision, the written
alternative and technical failure. Daily is replaced by a recording fake; nothing here calls a provider."""
import uuid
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
    from live_agent import rooms
    assert len(rooms.claim(1)) == 1  # claimed but not yet in any heartbeat: the slot is still taken
    r = b.post(f"{API}/me/interviews/{sb['id']}/live/join", json={"consent": True})
    assert r.status_code == 409 and "busy" in r.json()["error"]["message"]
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
    from sqlalchemy import select

    from app.modules.ai_usage.models import AiCall
    with SessionLocal() as db:
        call = db.scalar(select(AiCall).where(AiCall.capability == "live_interview", AiCall.subject_id == uuid.UUID(s["id"])))
    assert call is not None and call.prompt_tokens == 10 and call.completion_tokens == 5
    assert call.model == "anthropic/claude-haiku-5.5"


def _claimed_room(ops, monkeypatch, daily, email):
    from live_agent import rooms

    configure(monkeypatch)
    v = live_version(ops)
    e, _ = ready_expert(ops, email, "Round Nineteen")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
    [room_id] = rooms.claim(1)
    return e, s, room_id


def test_candidate_end_lets_the_agent_save_the_last_answer_then_the_sweeper_backs_it_up(ops, monkeypatch, daily):
    import asyncio

    from live_agent import rooms

    e, s, room_id = _claimed_room(ops, monkeypatch, daily, "end-wait@test.dev")
    got = e.ok("POST", f"{API}/me/interviews/{s['id']}/live/end")
    # The agent holds the call: the request is recorded and the agent is told to stop (it saves the held answer).
    assert got["status"] == "in_progress" and got["room"]["ending"] is True and not daily.of("delete_room")
    assert rooms.renew([room_id])[room_id][1] == "candidate_ended"
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True}, status=409)  # no rejoin
    rec = rooms.DbRecorder(room_id, s["id"], "m")
    assert asyncio.run(rec.segment({"seq": 1, "speaker": "candidate", "kind": "answer", "question_id": "q1", "text": "Late but in time."}))
    with SessionLocal() as db:  # the agent never finishes: after the grace period the sweeper finalises
        room = db.get(LiveInterviewRoom, room_id)
        room.end_requested_at = clock.now() - timedelta(seconds=live.END_REQUEST_GRACE_SECONDS + 1)
        db.commit()
        assert live.sweep(db) == 1
        db.commit()
    got = ops.ok("GET", f"{API}/ops/interviews/{s['id']}")
    assert got["status"] == "submitted" and got["answers"]["q1"]["text"] == "Late but in time."
    # Unconfirmed by the agent: the evidence may be incomplete, so it is a technical ending for ops to review or void.
    assert got["live"]["room"]["end_reason"] == "end_unconfirmed" and got["timing"]["technical_failure"] is True
    assert "q1" not in got["timing"]["unanswered"]
    # Sealed: once the room has ended no segment is written any more.
    assert asyncio.run(rec.segment({"seq": 2, "speaker": "candidate", "kind": "answer", "question_id": "q2", "text": "Too late."})) is False


def test_candidate_turns_count_by_when_they_were_spoken_and_extensions_stop_once_time_is_up(ops, monkeypatch, daily):
    import asyncio

    from live_agent import rooms

    e, s, room_id = _claimed_room(ops, monkeypatch, daily, "deadline-seal@test.dev")
    rec = rooms.DbRecorder(room_id, s["id"], "m")
    with SessionLocal() as db:
        deadline = db.get(InterviewSession, s["id"]).deadline_at
    spoken_late = (deadline + timedelta(seconds=2)).timestamp()
    assert asyncio.run(rec.segment({"seq": 1, "speaker": "candidate", "kind": "answer", "question_id": "q1",
                                    "text": "After time.", "ended_at": spoken_late})) is False
    assert asyncio.run(rec.confirm_deadline()) == deadline.timestamp()  # not yet: the agent keeps going
    clock.set_now(deadline + timedelta(seconds=1))
    try:
        assert asyncio.run(rec.confirm_deadline()) is None  # committed to the time-up close
        r = ops.post(f"{API}/ops/interviews/{s['id']}/adjust", json={"extra_minutes": 5, "reason": "Too late to apply"})
        assert r.status_code == 409 and "live_ending" in r.text
    finally:
        clock.set_now(None)


def test_a_failed_daily_expiry_update_refuses_the_extension(ops, monkeypatch, daily):
    from app.integrations.live.daily import DailyError

    e, s, _ = _claimed_room(ops, monkeypatch, daily, "expiry-fail@test.dev")

    def broken(*_a, **_k):
        raise DailyError("down")
    monkeypatch.setattr(daily, "set_room_expiry", broken)
    r = ops.post(f"{API}/ops/interviews/{s['id']}/adjust", json={"extra_minutes": 5, "reason": "Approved adjustment"})
    assert r.status_code == 503
    with SessionLocal() as db:
        assert (db.get(InterviewSession, s["id"]).timing or {}).get("extra_minutes") is None  # nothing half-applied


def test_failed_room_deletes_are_retried_by_the_sweeper(ops, monkeypatch, daily):
    from app.integrations.live.daily import DailyError

    configure(monkeypatch)
    v = live_version(ops)
    e, _ = ready_expert(ops, "delete-retry@test.dev", "Del Retry")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
    ok_delete = daily.delete_room

    def broken(*_a, **_k):
        raise DailyError("down")
    monkeypatch.setattr(daily, "delete_room", broken)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/end")  # no agent yet: ends at once, but Daily is down
    with SessionLocal() as db:
        room = db.query(LiveInterviewRoom).filter_by(session_id=s["id"]).one()
        assert room.status == "ended" and room.provider_closed is False
    monkeypatch.setattr(daily, "delete_room", ok_delete)
    with SessionLocal() as db:
        live.sweep(db)
        db.commit()
        room = db.query(LiveInterviewRoom).filter_by(session_id=s["id"]).one()
        assert room.provider_closed is True and daily.of("delete_room")


def test_own_room_is_never_reported_busy_and_live_state_is_not_cached(ops, monkeypatch, daily):
    e, s, _ = _claimed_room(ops, monkeypatch, daily, "own-room@test.dev")
    with SessionLocal() as db:  # every slot is now taken
        db.merge(LiveAgentHeartbeat(agent_id="test-agent", seen_at=clock.now(), capacity=1, running=1))
        db.commit()
    r = e.get(f"{API}/me/interviews/{s['id']}/live")
    assert r.status_code == 200 and r.json()["availability"]["available"] is True
    assert r.headers["cache-control"] == "private, no-store"


def test_live_versions_must_keep_required_questions_within_the_question_limit(ops):
    from tests.test_interview_library import interview_body

    body = interview_body(name="Live limit check", format="live", duration_minutes=10, max_questions=1)
    body["version"]["questions"] = [{**q, "required": True} for q in body["version"]["questions"]]  # q2 required too
    d = ops.ok("POST", f"{API}/ops/interview-library", 201, json=body)
    draft = d["versions"][0]
    r = ops.post(f"{API}/ops/interview-versions/{draft['id']}/publish", json={})
    assert r.status_code == 422 and "first 1 question" in r.text


def test_the_end_fallback_runs_from_the_candidates_page_without_any_agent(ops, monkeypatch, daily):
    e, s, room_id = _claimed_room(ops, monkeypatch, daily, "end-api@test.dev")
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/end")
    assert e.ok("GET", f"{API}/me/interviews/{s['id']}/live")["status"] == "in_progress"  # within the grace period
    with SessionLocal() as db:
        room = db.get(LiveInterviewRoom, room_id)
        room.end_requested_at = clock.now() - timedelta(seconds=live.END_REQUEST_GRACE_SECONDS + 1)
        db.commit()
    got = e.ok("GET", f"{API}/me/interviews/{s['id']}/live")  # no sweeper ran: the page's poll finalises it
    assert got["status"] == "submitted" and got["room"]["status"] == "ended" and got["room"]["end_reason"] == "end_unconfirmed"


def test_an_unsaved_last_answer_is_a_technical_ending_even_after_candidate_end(ops, monkeypatch, daily):
    import asyncio

    from live_agent import rooms

    e, s, room_id = _claimed_room(ops, monkeypatch, daily, "save-failed@test.dev")
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/end")
    asyncio.run(rooms.DbRecorder(room_id, s["id"], "m").finish("answer_save_failed", {}))
    got = ops.ok("GET", f"{API}/ops/interviews/{s['id']}")
    assert got["live"]["room"]["end_reason"] == "answer_save_failed" and got["timing"]["technical_failure"] is True


def test_an_unconfirmed_end_stays_technical_when_the_deadline_passes_first(ops, monkeypatch, daily):
    e, s, room_id = _claimed_room(ops, monkeypatch, daily, "end-deadline@test.dev")
    e.ok("POST", f"{API}/me/interviews/{s['id']}/live/end")
    with SessionLocal() as db:
        deadline = db.get(InterviewSession, s["id"]).deadline_at
    clock.set_now(deadline + timedelta(minutes=2))  # End never confirmed, and now the deadline has passed too
    try:
        got = ops.ok("GET", f"{API}/ops/interviews/{s['id']}")
        got = e.ok("GET", f"{API}/me/interviews/{s['id']}/live")
        assert got["room"]["end_reason"] == "end_unconfirmed"
    finally:
        clock.set_now(None)
    assert ops.ok("GET", f"{API}/ops/interviews/{s['id']}")["timing"]["technical_failure"] is True


def test_an_end_pressed_just_before_the_deadline_is_unconfirmed_not_a_deadline_ending(ops, monkeypatch, daily):
    e, s, room_id = _claimed_room(ops, monkeypatch, daily, "end-just-before@test.dev")
    with SessionLocal() as db:
        deadline = db.get(InterviewSession, s["id"]).deadline_at
        db.get(LiveInterviewRoom, room_id).lease_until = deadline + timedelta(seconds=5)  # the agent is still renewing
        db.commit()
    clock.set_now(deadline - timedelta(seconds=1))
    try:
        e.ok("POST", f"{API}/me/interviews/{s['id']}/live/end")
        assert ops.ok("GET", f"{API}/ops/interviews/{s['id']}")["status"] == "in_progress"  # left to the agent
        clock.set_now(deadline + timedelta(seconds=16))  # past the deadline grace; the End is only 17 s old
        got = ops.ok("GET", f"{API}/ops/interviews/{s['id']}")
        assert got["live"]["room"]["end_reason"] == "end_unconfirmed" and got["timing"]["technical_failure"] is True
    finally:
        clock.set_now(None)


def test_turning_live_off_for_a_drain_still_lets_a_running_call_rejoin(ops, monkeypatch, daily):
    e, s, room_id = _claimed_room(ops, monkeypatch, daily, "drain-rejoin@test.dev")
    configure(monkeypatch, live_interview_enabled=False)  # rollback step 1: stop offering it
    assert e.ok("GET", f"{API}/me/interviews/{s['id']}/live")["availability"]["available"] is True
    again = e.ok("POST", f"{API}/me/interviews/{s['id']}/live/join", json={"consent": True})
    assert again["token"]
    other = ready_expert(ops, "drain-new@test.dev", "New Candidate")[0]
    v2 = live_version(ops, name="Drain new interview")
    s2 = other.ok("POST", f"{API}/me/interview-catalogue/{v2['id']}/start", 201)
    r = other.request("POST", f"{API}/me/interviews/{s2['id']}/live/join", json={"consent": True})
    assert r.status_code == 409 and "live_unavailable" in r.text  # new calls are refused


def test_a_second_finish_never_overwrites_the_committed_telemetry(ops, monkeypatch, daily):
    import asyncio

    from live_agent import rooms

    e, s, room_id = _claimed_room(ops, monkeypatch, daily, "finish-twice@test.dev")
    rec = rooms.DbRecorder(room_id, s["id"], "m")
    monkeypatch.setattr(rooms.ai_usage, "record", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("usage down")))
    asyncio.run(rec.finish("completed", {"llm_tokens": {"prompt": 1, "completion": 1, "total": 2, "calls": 1}}))
    asyncio.run(rec.finish("agent_error", {"errors": [{"service": "agent", "fatal": True}]}))  # e.g. a crash handler
    with SessionLocal() as db:  # and a fresh recorder (another path) can't replace it either
        live.finalise(db, db.get(InterviewSession, s["id"]), "agent_error", telemetry={"errors": ["late"]})
        db.commit()
    got = ops.ok("GET", f"{API}/ops/interviews/{s['id']}")
    assert got["live"]["room"]["end_reason"] == "completed" and got["live"]["room"]["telemetry"]["llm_tokens"]["total"] == 2
