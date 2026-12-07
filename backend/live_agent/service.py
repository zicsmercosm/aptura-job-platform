"""Live interview agent service: runs Pipecat calls for rooms the API created, in its own process.

    python -m live_agent.service      (compose: `docker compose --profile live up live-agent`)

- Claims `requested` rooms with SELECT ... FOR UPDATE SKIP LOCKED, so one room gets exactly one agent, and runs at
  most LIVE_INTERVIEW_MAX_CONCURRENT calls. Each claim is a lease renewed every few seconds; a room whose agent stops
  renewing is closed by the sweeper (any agent) as a technical ending, never a failed result.
- Every few seconds it re-reads the session: an audited extension moves the call's deadline, and a candidate ending,
  an ops void or the room closing ends the call.
- Transcript segments are written as they happen; when a call ends the session is finalised through the API module
  (`app.modules.interviews.live.finalise`), the Daily room is deleted and token usage is logged per capability.
The API and the queue worker never import Pipecat; a long call never blocks a web request.
"""
from __future__ import annotations

import asyncio
import signal
import time
import uuid

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError

from app.core import clock
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.integrations.ai.openrouter_provider import provider_prefs
from app.integrations.live.daily import DailyClient, DailyError
from app.modules.interviews import live
from app.modules.interviews.models import InterviewSession, LiveInterviewRoom
from live_agent.pipeline import CallConfig, run_call
from live_agent.plan import Director
from live_agent.rooms import AGENT_ID, DbRecorder, claim, heartbeat, plan_from, renew, retire, sweep

POLL_SECONDS = 2
MAX_BACKOFF_SECONDS = 30
SYNC_SECONDS = 3
BOT_USER_ID = "aptura-ai-interviewer"


def prepare(room_id: uuid.UUID) -> tuple[CallConfig, Director, DbRecorder] | None:
    s_ = get_settings()
    with SessionLocal() as db:
        room = db.get(LiveInterviewRoom, room_id)
        s = db.get(InterviewSession, room.session_id)
        if s.status != "in_progress" or s.mode != "live" or not s.deadline_at or s.deadline_at <= clock.now():
            live._close_room(room)
            live.finalise(db, s, "deadline" if s.deadline_at and s.deadline_at <= clock.now() else "agent_error", room=room)
            db.commit()
            return None
        plan = plan_from(live.plan_for(db, s))
        room_url, room_name, cand, exp = room.room_url, room.room_name, room.candidate_user_id, room.expires_at
        deadline, session_id = s.deadline_at.timestamp(), s.id
    try:
        with DailyClient() as daily:
            bot_token = daily.create_token(room_name, user_id=BOT_USER_ID, user_name="Aptura AI interviewer",
                                           expires_at=int(exp.timestamp()), eject_at_expiry=False)
        # Not ejected at expiry: the agent must stay to say the time-up line and save the end of the call; the
        # room itself still closes at its expiry and the call has a hard stop.
    except DailyError as exc:
        logger.error(f"Room {room_name}: {exc}")
        with SessionLocal() as db:
            room = db.get(LiveInterviewRoom, room_id, with_for_update=True)
            live._close_room(room)
            live.finalise(db, db.get(InterviewSession, session_id), "room_error", room=room)
            db.commit()
        return None
    model = s_.resolved_model("live_interview")
    cfg = CallConfig(
        room_url=room_url, bot_token=bot_token, candidate_user_id=cand, deadline=deadline,
        openrouter_api_key=s_.openrouter_api_key.get_secret_value(), deepgram_api_key=s_.deepgram_api_key.get_secret_value(),
        llm_model=model, provider_prefs=provider_prefs(structured=False),
        stt_model=s_.live_interview_stt_model, stt_language=s_.live_interview_stt_language,
        tts_voice=s_.live_interview_tts_voice or "aura-2-helena-en", mip_opt_out=s_.deepgram_mip_opt_out,
        max_output_tokens=s_.live_interview_max_output_tokens, reasoning_effort=s_.openrouter_reasoning_effort,
        join_grace_seconds=s_.live_interview_join_grace_seconds, stop=asyncio.Event())
    return cfg, Director(plan, deadline=deadline), DbRecorder(room_id, session_id, model)


async def run_room(room_id: uuid.UUID, controls: dict, stopping: asyncio.Event | None = None) -> None:
    prepared = await asyncio.to_thread(prepare, room_id)
    if prepared is None:
        return
    cfg, director, rec = prepared
    controls[room_id] = cfg
    if stopping is not None and stopping.is_set():
        # Shutdown began while this room was being prepared: it never starts, and is closed as a technical ending.
        controls.pop(room_id, None)
        await rec.finish("agent_shutdown", {"errors": [{"service": "agent", "fatal": False}]})
        return
    try:
        reason = await run_call(cfg, director, rec)
        logger.info(f"Room {room_id} ended: {reason}")
    except Exception as exc:  # noqa: BLE001 - one call's failure must not stop the service
        logger.exception(f"Room {room_id} crashed: {type(exc).__name__}")
        await rec.finish("agent_error", {"errors": [{"service": "agent", "fatal": True}]})
    finally:
        controls.pop(room_id, None)


async def main() -> None:
    s = get_settings()
    ready = live.agent_config_complete() and s.live_interview_transport == "daily"
    if not ready:
        logger.warning("Live interview agent configuration is incomplete (LIVE_INTERVIEW_ENABLED, DAILY_API_KEY, "
                       "DEEPGRAM_API_KEY, OpenRouter LLM); idling without offering the live format.")
    running: dict[uuid.UUID, asyncio.Task] = {}
    controls: dict[uuid.UUID, CallConfig] = {}
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stopping.set)
        except NotImplementedError:
            pass
    last_sync = 0.0
    failures = 0
    logger.info(f"Live interview agent {AGENT_ID} started (max {s.live_interview_max_concurrent} concurrent calls)")
    try:
        while not stopping.is_set():
            for rid, t in list(running.items()):
                if t.done():
                    running.pop(rid)
            wait = POLL_SECONDS
            try:
                await _tick(s, ready, running, controls, stopping, last_sync)
                if running and time.time() - last_sync >= SYNC_SECONDS:
                    last_sync = time.time()
                failures = 0
            except SQLAlchemyError as exc:
                # A database restart or network blip must not kill the service (and every call it runs): back off
                # and retry. Running calls keep going; their leases are renewed once the database is back.
                failures += 1
                wait = min(MAX_BACKOFF_SECONDS, POLL_SECONDS * 2 ** min(failures, 5))
                logger.warning(f"Database unavailable ({type(exc).__name__}); retrying in {wait}s")
            try:
                await asyncio.wait_for(stopping.wait(), timeout=wait)
            except asyncio.TimeoutError:
                pass
    finally:
        logger.info("Shutting down: ending running calls")
        stopping.set()  # rooms still being prepared see this and don't start
        for cfg in controls.values():
            cfg.stop_reason = "agent_shutdown"
            cfg.stop.set()
        if running:
            await asyncio.wait(running.values(), timeout=30)
        if ready:
            try:
                await asyncio.to_thread(retire)
            except SQLAlchemyError:
                pass  # the heartbeat goes stale on its own within seconds


async def _tick(s, ready: bool, running: dict, controls: dict, stopping: asyncio.Event, last_sync: float) -> None:
    if ready:
        await asyncio.to_thread(heartbeat, s.live_interview_max_concurrent, len(running))
        await asyncio.to_thread(sweep)
        for rid in await asyncio.to_thread(claim, s.live_interview_max_concurrent - len(running)):
            running[rid] = asyncio.create_task(run_room(rid, controls, stopping))
    if running and time.time() - last_sync >= SYNC_SECONDS:
        for rid, (deadline, stop) in (await asyncio.to_thread(renew, list(running))).items():
            cfg = controls.get(rid)
            if cfg is None:
                continue
            if deadline and abs(deadline - cfg.deadline) > 0.5:
                cfg.deadline = deadline  # audited extension: the call's own watcher picks it up
            if stop == "deadline":
                continue  # the call's own deadline watcher committed to this close and is saying the time-up line
            if stop and not cfg.stop.is_set():
                cfg.stop_reason = stop if stop in ("candidate_ended", "voided") else "room_closed"
                cfg.stop.set()


if __name__ == "__main__":
    asyncio.run(main())
