"""Live AI interviews (experimental): a real-time voice/video conversation as an optional format of a published
interview version. Everything else is the existing interview system: the version, its attempts, the server deadline,
qualification reuse, job and project requirements, evaluation and the human decision.

FastAPI owns the session: who may join, the attempt, the deadline and the result. The live agent process
(`python -m live_agent.service`) only runs calls for rooms this module created, writes the transcript as it goes, and
hands the session back through `finalise`. The model never decides an outcome or changes time.

Video is communication only: the agent never receives camera frames, and nothing is recorded.
"""
from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.db import get_locked
from app.core.errors import DomainError, conflict, not_found
from app.integrations.live.daily import DailyClient, DailyError
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile
from app.modules.interviews.models import (InterviewSession, InterviewTranscriptSegment, InterviewVersion,
                                           LiveAgentHeartbeat, LiveInterviewRoom)
from app.modules.notifications.service import notify_ops

# The room (and the candidate's ability to stay in it) ends this long after the server deadline: enough for the
# interviewer's "time is up" sentence, never enough for another answer (the agent stops accepting at the deadline).
ROOM_GRACE_SECONDS = 20
# Agent leases: an agent renews every few seconds; a room whose lease lapsed this long is treated as abandoned.
LEASE_SECONDS = 30
# answer_save_failed: the agent could not save the candidate's last answer. end_unconfirmed: the candidate (or the time
# limit) ended the call but the agent never confirmed it saved the answer in progress. Both mean the evidence may be
# incomplete, so ops review or void them like any technical ending.
TECHNICAL_ENDINGS = {"provider_failure", "agent_lost", "agent_error", "room_error", "agent_shutdown", "hard_stop",
                     "answer_save_failed", "end_unconfirmed"}
# How long the candidate's "End" waits for the agent to save the last answer and close the call itself; after this the
# sweeper closes the room and finalises without it.
END_REQUEST_GRACE_SECONDS = 20
DISCLOSURE_TEMPLATE = (
    "This is an AI interview. An automated interviewer (not a person) speaks with you in real time. Your speech is sent "
    "to Deepgram for transcription and the interviewer's voice, and the transcript to an AI model ({model} via "
    "OpenRouter) to run the conversation. Audio and video are not recorded; only the transcript and timing are kept "
    "for review. Your camera is shown to you only: video is not analysed and nothing is inferred from your face, "
    "voice, accent or manner. A person at Aptura reviews the transcript and makes the decision. You can choose the "
    "written timed format instead, or ask Support for an adjustment.")


def disclosure() -> str:
    """The notice names the model the agent will actually use (LIVE_INTERVIEW_MODEL can override the default)."""
    try:
        model = get_settings().resolved_model("live_interview")
    except Exception:  # noqa: BLE001 - an unresolvable model never hides the notice
        model = None
    return DISCLOSURE_TEMPLATE.format(model=f"the model {model}" if model else "a large language model")


def get_daily() -> DailyClient:
    """Factory so tests can replace the Daily client with a mock transport."""
    return DailyClient()


AGENT_FRESH_SECONDS = 20
LIVE_CAPACITY_LOCK = 0x4C495645  # transaction-scoped advisory lock key for live capacity ("LIVE")


def agent_config_complete() -> bool:
    """What an agent process needs before it may report itself available (checked by the agent, not the API)."""
    s = get_settings()
    return bool(s.live_interview_enabled and s.daily_api_key and s.deepgram_api_key and s.openrouter_api_key
                and s.resolved_llm_provider == "openrouter")


def availability(db: Session | None = None) -> dict:
    """Whether the live format can run here. Missing configuration only makes it unavailable; it never stops startup.
    The API itself holds only the Daily key (rooms and tokens); speech and model keys live with the agent, which
    reports a heartbeat only when its configuration is complete."""
    s = get_settings()
    if not s.live_interview_enabled:
        return {"available": False, "transport": None, "reason": "Live AI interviews are turned off in this environment."}
    if s.live_interview_transport == "fixture":
        return {"available": True, "transport": "fixture", "reason": None}
    if not s.daily_api_key:
        return {"available": False, "transport": "daily", "reason": "Live AI interviews are not configured here."}
    if db is not None:
        from sqlalchemy import func

        since = clock.now() - timedelta(seconds=AGENT_FRESH_SECONDS)
        cap = db.scalar(select(func.coalesce(func.sum(LiveAgentHeartbeat.capacity), 0))
                        .where(LiveAgentHeartbeat.seen_at >= since))
        if not cap:
            return {"available": False, "transport": "daily",
                    "reason": "The live interviewer is offline right now. Try again later or use the written format."}
        # Every open Daily room holds a slot from the moment it is created (requested, claimed or running), counted
        # from the rooms themselves rather than the agents' last heartbeat, so a claim can't open a gap.
        in_use = db.scalar(select(func.count()).select_from(LiveInterviewRoom)
                           .where(LiveInterviewRoom.status != "ended", LiveInterviewRoom.transport == "daily")) or 0
        if in_use >= cap:
            return {"available": False, "transport": "daily", "busy": True,
                    "reason": "All live interview slots are busy. Try again in a few minutes or use the written format."}
    return {"available": True, "transport": "daily", "reason": None}


def _availability_for(db: Session, open_room: "LiveInterviewRoom | None") -> dict:
    """Availability as one candidate sees it. Their own open room stays joinable while live interviews are being
    drained (LIVE_INTERVIEW_ENABLED=false only stops new calls) and never waits for a free slot."""
    if open_room is not None:
        if open_room.transport == "fixture":
            return {"available": True, "transport": "fixture", "reason": None}
        if get_settings().daily_api_key:
            return {"available": True, "transport": "daily", "reason": None}
    return availability(None if open_room is not None else db)


def version_of(db: Session, s: InterviewSession) -> InterviewVersion | None:
    return db.get(InterviewVersion, s.version_id) if s.version_id else None


def is_live_format(db: Session, s: InterviewSession) -> bool:
    v = version_of(db, s)
    return bool(v and v.format == "live")


def plan_for(db: Session, s: InterviewSession) -> dict:
    """The candidate-safe interview plan the agent receives: no rubric, reviewer guidance or answer keys."""
    v = version_of(db, s)
    minutes = (s.timing or {}).get("duration_minutes") or (v.duration_minutes if v else 20)
    main = [q for q in s.questions if q.get("source") != "adaptive"]
    return {
        "title": v.definition.name if v else "Interview",
        "instructions": s.instructions or "",
        "questions": [{"id": q["id"], "prompt": q["prompt"], "competency": q.get("competency")} for q in main],
        "competencies": list(v.competencies or v.definition.competencies or []) if v else [],
        "duration_seconds": int(minutes * 60),
        "max_questions": (v.max_questions if v and v.max_questions else len(main)),
        "max_followups": v.max_followups if v and v.adaptive else 0,
        "adaptive": bool(v and v.adaptive),
        "interviewer_instructions": v.interviewer_instructions if v else "",
        "example_questions": list(v.example_questions or []) if v else [],
    }


def _mine(db: Session, expert: ExpertProfile, session_id: uuid.UUID) -> InterviewSession:
    s = get_locked(db, InterviewSession, session_id)
    if s is None or s.expert_id != expert.id:
        raise not_found("Interview")  # never reveals another account's interview
    return s


def _room(db: Session, s: InterviewSession, lock: bool = False) -> LiveInterviewRoom | None:
    q = select(LiveInterviewRoom).where(LiveInterviewRoom.session_id == s.id)
    if lock:
        q = q.with_for_update()
    return db.scalar(q)


def _expiry(s: InterviewSession) -> datetime:
    return s.deadline_at + timedelta(seconds=ROOM_GRACE_SECONDS)


def choose_written(db: Session, expert: ExpertProfile, session_id: uuid.UUID) -> InterviewSession:
    """The accessible alternative: answer the same interview in the written timed format. Only before a live call has
    started; afterwards a change needs an audited ops void or adjustment."""
    s = _mine(db, expert, session_id)
    if not is_live_format(db, s):
        raise conflict("not_live", "This interview is already in the written format")
    if s.mode == "live" or _room(db, s) is not None:
        raise conflict("live_started", "The live interview has started; ask Support if you need another format")
    if s.status not in ("invited", "in_progress"):
        raise conflict("interview_closed", "This interview has already been submitted")
    s.mode = "written"
    audit.record(db, actor_id=expert.user_id, entity_type="interview", entity_id=s.id, expert_id=expert.id,
                 action="interview_format_chosen", meta={"mode": "written"})
    return s


def join(db: Session, expert: ExpertProfile, user: User, session_id: uuid.UUID, consent: bool,
         declarations: list[str] | None = None) -> dict:
    """Start (or rejoin) the live interview: one private room per session, a fresh short-lived room-scoped token for
    this candidate only. Rejoining never moves the deadline."""
    from app.modules.interviews import service

    s = _mine(db, expert, session_id)
    existing = _room(db, s)
    rejoin = existing is not None and existing.status != "ended"
    if not rejoin and get_settings().live_interview_transport == "daily":
        # Serialise "is a slot free?" with the room insert across sessions, so two candidates can't take one slot.
        from sqlalchemy import text

        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LIVE_CAPACITY_LOCK})
    # A rejoin to a room that already has its agent never waits for a free slot, and still works during a drain.
    avail = _availability_for(db, existing if rejoin else None)
    if not avail["available"]:
        raise DomainError("live_unavailable", avail["reason"] or "Live interviews are unavailable", 409)
    if not is_live_format(db, s):
        raise conflict("not_live", "This interview uses the written format")
    if s.mode == "written":
        raise conflict("written_chosen", "You chose the written format for this interview")
    if not consent:
        raise DomainError("consent_required", "Confirm that you have read the AI and audio-processing notice", 422)
    if service.finalise_if_expired(db, s):
        db.commit()
        raise conflict("interview_time_up", "Time is up. Your saved answers were sent for review.")
    room = _room(db, s, lock=True)
    if room is not None and (room.status == "ended" or room.end_requested):
        raise conflict("live_ended", "This live interview has ended. Your answers were sent for review.")
    first = s.mode != "live"
    s.mode = "live"
    db.flush()  # service.start re-reads the row under its lock
    if s.status == "invited":
        service.start(db, expert, s.id, declarations)  # sets started_at and the server deadline, audited; attempt rules unchanged
    else:
        service._open(s)
    if s.deadline_at is None:
        raise DomainError("live_needs_duration", "This live interview has no duration configured", 409)
    exp = _expiry(s)
    if room is None:
        name = f"iv-{secrets.token_hex(10)}"
        candidate_id = str(uuid.uuid4())
        if avail["transport"] == "fixture":
            url = f"fixture://live/{name}"
        else:
            try:
                url = get_daily().create_room(name, int(exp.timestamp())).url
            except DailyError:
                raise DomainError("live_room_failed", "The interview room could not be created. Please try again; "
                                  "this does not use an attempt.", 503) from None
        room = LiveInterviewRoom(session_id=s.id, room_name=name, room_url=url, transport=avail["transport"],
                                 candidate_user_id=candidate_id, expires_at=exp, status="requested", events=[], telemetry={})
        db.add(room)
        db.flush()
    room.joins += 1
    if avail["transport"] == "fixture":
        token = "fixture"
    else:
        try:
            token = get_daily().create_token(room.room_name, user_id=room.candidate_user_id, user_name=expert.full_name[:60],
                                             expires_at=int(exp.timestamp()), eject_at_expiry=False)
        except DailyError:
            raise DomainError("live_token_failed", "Could not connect you to the interview room. Please try again.", 503) from None
    audit.record(db, actor_id=user.id, entity_type="interview", entity_id=s.id, expert_id=expert.id,
                 action="live_interview_joined" if first else "live_interview_rejoined",
                 meta={"room": room.room_name, "join": room.joins, "deadline_at": s.deadline_at.isoformat()})
    return {"room_url": room.room_url, "token": token, "transport": room.transport,
            "deadline_at": s.deadline_at.isoformat(), "server_now": clock.now().isoformat()}


def request_end(db: Session, expert: ExpertProfile, session_id: uuid.UUID) -> dict:
    """The candidate ends the interview early (after a confirmation in the UI). The call is closed and what was said
    is finalised for review."""
    s = _mine(db, expert, session_id)
    room = _room(db, s, lock=True)
    if room is None or room.status == "ended":
        return state(db, expert, session_id, locked=s)
    if room.end_requested:
        end_if_overdue(db, s, room)
        return state(db, expert, session_id, locked=s)  # already ending
    room.end_requested, room.end_requested_at = "candidate_ended", clock.now()
    if not _agent_running(room):
        # No agent holds the call (fixture, or still waiting for one): nothing to flush, end now.
        _close_room(room)
        finalise(db, s, "candidate_ended", room=room)
    # Otherwise the agent sees the request within seconds, saves the answer in progress and finalises; the sweeper
    # finalises after END_REQUEST_GRACE_SECONDS if it doesn't.
    audit.record(db, actor_id=expert.user_id, entity_type="interview", entity_id=s.id, expert_id=expert.id,
                 action="live_interview_ended_by_candidate")
    return state(db, expert, session_id, locked=s)


def end_if_overdue(db: Session, s: InterviewSession, room: LiveInterviewRoom, past_deadline: bool = False) -> bool:
    """An End (candidate or time limit) that the agent has not confirmed within the grace period, or whose agent lease
    lapsed: close the room and finalise as end_unconfirmed, a technical ending, because the answer that was in
    progress may not have been saved. past_deadline: the session's deadline grace has also run out, so a candidate End
    the agent still hasn't confirmed counts as unconfirmed whatever its age (pressed just before the deadline, it can
    be younger than the End grace). Caller holds the session and room locks."""
    if room.status == "ended" or not room.end_requested:
        return False
    now = clock.now()
    overdue = room.end_requested_at is None or room.end_requested_at < now - timedelta(seconds=END_REQUEST_GRACE_SECONDS)
    lapsed = room.lease_until is not None and room.lease_until < now - timedelta(seconds=LEASE_SECONDS)
    stale_candidate_end = past_deadline and room.end_requested == "candidate_ended"
    if not (overdue or lapsed or stale_candidate_end or room.status == "requested"):
        return False
    _close_room(room)
    finalise(db, s, "end_unconfirmed", room=room)
    return True


def _agent_running(room: LiveInterviewRoom) -> bool:
    return room.transport == "daily" and room.status in ("claimed", "active") and room.lease_until is not None \
        and room.lease_until >= clock.now()


def _delete_provider_room(room: LiveInterviewRoom) -> None:
    """Delete the Daily room; remember success so the sweeper retries only failures."""
    if room.transport != "daily":
        room.provider_closed = True
        return
    try:
        get_daily().delete_room(room.room_name)  # disconnects everyone; the agent sees the call end
        room.provider_closed = True
    except DailyError:
        # Retried by the sweeper; once the room's own expiry has passed Daily has removed everyone anyway.
        room.provider_closed = room.expires_at is not None and room.expires_at < clock.now()


def _close_room(room: LiveInterviewRoom) -> None:
    if not room.provider_closed:
        _delete_provider_room(room)
    room.status = "ended"
    room.ended_at = room.ended_at or clock.now()


def state(db: Session, expert: ExpertProfile, session_id: uuid.UUID, locked: InterviewSession | None = None) -> dict:
    """What the interview page polls: availability, the authoritative deadline and the saved transcript."""
    s = locked or _mine(db, expert, session_id)
    room = _room(db, s)
    if room is not None and room.transport == "fixture" and room.status != "ended":
        _fixture_advance(db, s, room)
    if room is not None and room.end_requested and room.status != "ended":
        # The End fallback also runs here (the candidate's page polls while it shows "Finishing"), so it does not
        # depend on an agent or sweeper surviving.
        locked_room = _room(db, s, lock=True)
        if locked_room is not None:
            end_if_overdue(db, s, locked_room)
    # The candidate's own open room is never "busy": rejoining it doesn't need a free slot (same rule as join).
    own = room is not None and room.status != "ended"
    return {
        "format": "live" if is_live_format(db, s) else "async", "mode": s.mode, "status": s.status,
        "availability": _availability_for(db, room if own else None), "disclosure": disclosure(),
        "deadline_at": s.deadline_at.isoformat() if s.deadline_at else None, "server_now": clock.now().isoformat(),
        "room": None if room is None else {"status": room.status, "end_reason": room.end_reason, "transport": room.transport,
                                           "ending": bool(room.end_requested) and room.status != "ended"},
        "transcript": [_segment_out(x) for x in transcript(db, s.id)],
    }


def _segment_out(x: InterviewTranscriptSegment) -> dict:
    return {"seq": x.seq, "speaker": x.speaker, "kind": x.kind, "question_id": x.question_id, "text": x.text,
            "uncertain": x.uncertain, "interrupted": x.interrupted,
            "at": (x.ended_at or x.started_at).isoformat() if (x.ended_at or x.started_at) else None}


def transcript(db: Session, session_id: uuid.UUID) -> list[InterviewTranscriptSegment]:
    return list(db.scalars(select(InterviewTranscriptSegment).where(InterviewTranscriptSegment.session_id == session_id)
                           .order_by(InterviewTranscriptSegment.seq)))


def save_segment(db: Session, session_id: uuid.UUID, seg: dict) -> None:
    """Insert or update one transcript segment (a growing answer keeps its seq). Text is bounded."""
    row = db.scalar(select(InterviewTranscriptSegment).where(InterviewTranscriptSegment.session_id == session_id,
                                                             InterviewTranscriptSegment.seq == int(seg["seq"])))
    if row is None:
        row = InterviewTranscriptSegment(session_id=session_id, seq=int(seg["seq"]))
        db.add(row)
    row.speaker = str(seg.get("speaker", "interviewer"))[:16]
    row.kind = str(seg.get("kind", "other"))[:16]
    row.question_id = (str(seg["question_id"])[:64] if seg.get("question_id") else None)
    row.text = str(seg.get("text", ""))[:8000]
    row.started_at = _ts(seg.get("started_at"))
    row.ended_at = _ts(seg.get("ended_at"))
    c = seg.get("stt_confidence")
    row.stt_confidence = float(c) if isinstance(c, (int, float)) else None
    row.uncertain = bool(seg.get("uncertain"))
    row.interrupted = bool(seg.get("interrupted"))


def _ts(v) -> datetime | None:
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v, tz=timezone.utc)
    return v if isinstance(v, datetime) else None


def build_answers(db: Session, s: InterviewSession) -> dict:
    """Turn the speaker-attributed transcript into the session's answers, one entry per main question: the candidate's
    words (answers and follow-up answers) plus the exchange itself for reviewers. Questions never reached stay empty."""
    answers: dict = {}
    for x in transcript(db, s.id):
        if not x.question_id:
            continue
        a = answers.setdefault(x.question_id, {"text": "", "transcript_source": "live", "uncertain": False, "exchange": []})
        a["exchange"].append({"speaker": x.speaker, "kind": x.kind, "text": x.text, "uncertain": x.uncertain})
        if x.speaker == "candidate" and x.kind == "answer" and x.text.strip():
            a["text"] = f"{a['text']}\n{x.text.strip()}".strip()
            a["uncertain"] = a["uncertain"] or x.uncertain
    return {k: v for k, v in answers.items() if v["text"] or v["exchange"]}


def finalise(db: Session, s: InterviewSession, reason: str, room: LiveInterviewRoom | None = None,
             telemetry: dict | None = None) -> None:
    """Hand a live session back for review. Idempotent: called by the agent when a call ends, by the candidate ending
    early, by the sweeper and by the deadline check; whichever comes later only refreshes the answers. A technical
    ending is flagged for ops (who can void it so it does not count) and is never a failed result."""
    room = room or _room(db, s, lock=True)
    if room is not None:
        if room.status != "ended":
            room.status, room.ended_at = "ended", clock.now()
        room.end_reason = room.end_reason or reason
        if telemetry and not room.telemetry:
            room.telemetry = telemetry  # the first complete record wins; a later error path never overwrites it
    main = [q["id"] for q in s.questions if q.get("source") != "adaptive"]
    if s.status in ("in_progress", "submitted") and s.mode == "live":
        s.answers = {**{k: v for k, v in (s.answers or {}).items() if v.get("transcript_source") != "live"}, **build_answers(db, s)}
        if s.status == "submitted" and s.timing and "unanswered" in s.timing:
            # A refresh after submission keeps the review metadata in step with the answers it just rebuilt.
            s.timing = {**s.timing, "unanswered": [q for q in main if not (s.answers.get(q) or {}).get("text")]}
    if s.status != "in_progress":
        return
    now = clock.now()
    s.status = "submitted"
    s.submitted_at = min(now, s.deadline_at) if s.deadline_at else now
    unanswered = [q for q in main if not (s.answers.get(q) or {}).get("text")]
    technical = reason in TECHNICAL_ENDINGS
    s.timing = {**(s.timing or {}), "finalised_by": "live", "end_reason": reason, "unanswered": unanswered,
                "finalised_at": now.isoformat(), **({"technical_failure": True} if technical else {})}
    audit.record(db, actor_id=None, entity_type="interview", entity_id=s.id, expert_id=s.expert_id,
                 action="live_interview_finalised", meta={"reason": reason, "unanswered": unanswered, "technical": technical})
    e = db.get(ExpertProfile, s.expert_id)
    title = (f"Live interview ended by a technical problem: {e.full_name} (review or void; never counted as a fail)"
             if technical else f"Live interview submitted: {e.full_name}")
    from app.modules.access.resolve import projects_of_session
    from app.modules.notifications.service import notify_ops_projects

    notify_ops_projects(db, "interview_submitted", title, "", f"/ops/interviews/{s.id}", projects_of_session(db, s))


def on_adjusted(db: Session, s: InterviewSession) -> None:
    """After an audited extension, the live room's expiry follows the new deadline (the agent re-reads it too)."""
    room = _room(db, s, lock=True)
    if room is None or room.status == "ended" or s.deadline_at is None:
        return
    if room.end_requested:
        # The call is already ending (the candidate ended it, or the agent committed to the time-up close).
        raise conflict("live_ending", "The live call is already ending; this extension can't apply to it")
    room.expires_at = _expiry(s)
    if room.transport == "daily":
        try:
            get_daily().set_room_expiry(room.room_name, int(room.expires_at.timestamp()))
        except DailyError:
            # Without the new expiry Daily would close the room at the old time: refuse instead of half-applying.
            raise DomainError("live_room_update_failed", "The live room's time could not be extended. Try again.",
                              503) from None


def on_voided(db: Session, s: InterviewSession) -> None:
    room = _room(db, s, lock=True)
    if room is not None and room.status != "ended":
        room.end_requested = "voided"
        room.end_reason = "voided"
        _close_room(room)


def sweep(db: Session) -> int:
    """Close rooms nobody is running any more: past the deadline, or whose agent stopped renewing its lease. Run by
    the live agent service and safe to run anywhere (row locks, idempotent)."""
    now = clock.now()
    # Candidates only (no locks): each is re-checked under its locks, taken session first then room, the same order
    # as the API and the agent, so the sweeper never deadlocks with them.
    candidates = db.execute(select(LiveInterviewRoom.id, LiveInterviewRoom.session_id)
                            .where(LiveInterviewRoom.status != "ended")).all()
    closed = 0
    for room_id, session_id in candidates:
        s = db.scalar(select(InterviewSession).where(InterviewSession.id == session_id)
                      .with_for_update(skip_locked=True).execution_options(populate_existing=True))
        if s is None:
            continue
        room = db.scalar(select(LiveInterviewRoom).where(LiveInterviewRoom.id == room_id)
                         .with_for_update(skip_locked=True).execution_options(populate_existing=True))
        if room is None or room.status == "ended":
            continue
        lost = room.status in ("claimed", "active") and room.lease_until is not None and \
            room.lease_until < now - timedelta(seconds=LEASE_SECONDS)
        expired = room.expires_at < now
        unclaimed_too_long = room.status == "requested" and s.deadline_at is not None and s.deadline_at < now
        end_overdue = room.end_requested is not None and (
            room.end_requested_at is None or room.end_requested_at < now - timedelta(seconds=END_REQUEST_GRACE_SECONDS))
        if room.transport == "fixture" and not (expired or lost or end_overdue):
            continue
        if lost or expired or unclaimed_too_long or end_overdue:
            reason = "end_unconfirmed" if end_overdue else \
                ("agent_lost" if lost else ("deadline" if room.status != "requested" else "agent_error"))
            _close_room(room)
            finalise(db, s, reason, room=room)
            closed += 1
    # Provider cleanup that failed earlier (Daily unreachable when the call ended): retry until it succeeds or the
    # room's own expiry has removed everyone.
    for room in db.scalars(select(LiveInterviewRoom).where(LiveInterviewRoom.status == "ended",
                                                           LiveInterviewRoom.transport == "daily",
                                                           LiveInterviewRoom.provider_closed.is_(False))
                           .with_for_update(skip_locked=True).limit(20)).all():
        _delete_provider_room(room)
    return closed


# --- Fixture transport ---------------------------------------------------------------------------------------------
# No media and no providers: a scripted, labelled conversation revealed as time passes, so the UI, persistence,
# finalisation, evaluation and the human decision can be exercised in tests and hosted verification.

FIXTURE_STEP_SECONDS = 4


def _fixture_script(db: Session, s: InterviewSession) -> list[dict]:
    plan = plan_for(db, s)
    qs = plan["questions"][: plan["max_questions"]]
    out = [{"speaker": "interviewer", "kind": "intro", "question_id": qs[0]["id"] if qs else None,
            "text": f"[Fixture] Hello, I'm Aptura's AI interviewer, not a person. {qs[0]['prompt'] if qs else ''}"}]
    for i, q in enumerate(qs):
        if i:
            out.append({"speaker": "interviewer", "kind": "question", "question_id": q["id"], "text": f"[Fixture] {q['prompt']}"})
        out.append({"speaker": "candidate", "kind": "answer", "question_id": q["id"],
                    "text": f"[Fixture transcript] Synthetic spoken answer to question {i + 1}, describing the approach step by step."})
    out.append({"speaker": "interviewer", "kind": "close", "question_id": None,
                "text": "[Fixture] Thank you, that's the end of the interview. A person will review your answers."})
    return out


def _fixture_advance(db: Session, s: InterviewSession, room: LiveInterviewRoom) -> None:
    if s.started_at is None:
        return
    script = _fixture_script(db, s)
    elapsed = (clock.now() - s.started_at).total_seconds()
    shown = min(len(script), int(elapsed // FIXTURE_STEP_SECONDS) + 1)
    have = {x.seq for x in transcript(db, s.id)}
    for i, seg in enumerate(script[:shown], start=1):
        if i not in have:
            save_segment(db, s.id, {**seg, "seq": i, "ended_at": clock.now()})
    room.status = "active"
    db.flush()
    if shown == len(script):
        finalise(db, s, "completed", room=room,
                 telemetry={"transport": "fixture", "stt": None, "tts": None, "llm": None, "note": "scripted fixture"})
    elif s.deadline_at and clock.now() > s.deadline_at:
        finalise(db, s, "deadline", room=room, telemetry={"transport": "fixture"})
