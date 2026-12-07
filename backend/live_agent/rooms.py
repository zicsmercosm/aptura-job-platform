"""Database side of the live interview agent (no Pipecat imports, so it is unit-tested with the backend): room
claims with leases, lease renewal with deadline/stop sync, the sweeper, and the recorder that writes the transcript and
finalises the session through the API module."""
from __future__ import annotations

import asyncio
import os
import socket
import uuid
from datetime import timedelta

from sqlalchemy import select

import logging

import app.core.models_registry  # noqa: F401  (every table, so relationships resolve outside the API)
from app.core import clock
from app.core.db import SessionLocal
from app.modules.ai_usage import service as ai_usage
from app.modules.interviews import live
from app.modules.interviews.models import InterviewSession, LiveAgentHeartbeat, LiveInterviewRoom
from live_agent.plan import PROMPT_VERSION, InterviewPlan, PlannedQuestion

logger = logging.getLogger(__name__)  # stdlib: this module also runs with the backend (no loguru there)
AGENT_ID = f"{socket.gethostname()[:40]}-{os.getpid()}"


def plan_from(d: dict) -> InterviewPlan:
    return InterviewPlan(
        title=d["title"], instructions=d["instructions"],
        questions=tuple(PlannedQuestion(q["id"], q["prompt"], q.get("competency")) for q in d["questions"]),
        competencies=tuple(d["competencies"]), duration_seconds=d["duration_seconds"], max_questions=d["max_questions"],
        max_followups=d["max_followups"], adaptive=d["adaptive"], interviewer_instructions=d["interviewer_instructions"],
        example_questions=tuple(d["example_questions"]))


class DbRecorder:
    """Writes the call's transcript and events to Postgres from a worker thread (the event loop never blocks)."""

    def __init__(self, room_id: uuid.UUID, session_id: uuid.UUID, model: str):
        self.room_id, self.session_id, self.model = room_id, session_id, model
        self.finished = False  # set once the final state is committed; a later error path never finalises again

    async def segment(self, seg: dict) -> bool:
        return await asyncio.to_thread(self._segment, seg)

    def _segment(self, seg: dict) -> bool:
        """Save one segment unless the call is sealed. Locks session then room (the order finalise uses), so a segment
        either lands before the session is finalised or is refused; it never slips in afterwards."""
        with SessionLocal() as db:
            s = db.get(InterviewSession, self.session_id, with_for_update=True)
            room = db.get(LiveInterviewRoom, self.room_id, with_for_update=True)
            if room is None or room.status == "ended":
                return False
            if seg.get("speaker") == "candidate":
                if s.status != "in_progress":
                    return False
                # A candidate turn counts if it ended by the deadline (judged by when it was spoken, not when the
                # database write happens); after the deadline only the interviewer's closing lines are kept.
                spoken = live._ts(seg.get("ended_at")) or clock.now()
                if s.deadline_at and spoken > s.deadline_at:
                    return False
            live.save_segment(db, self.session_id, seg)
            db.commit()
            return True

    async def confirm_deadline(self) -> float | None:
        """Re-read the authoritative deadline before closing for time. If it has really passed, commit to the close
        (an extension is refused from then on) and return None; otherwise return the new deadline (unix)."""
        return await asyncio.to_thread(self._confirm_deadline)

    def _confirm_deadline(self) -> float | None:
        with SessionLocal() as db:
            s = db.get(InterviewSession, self.session_id, with_for_update=True)
            room = db.get(LiveInterviewRoom, self.room_id, with_for_update=True)
            if s.deadline_at and s.deadline_at > clock.now() and room.status != "ended" and not room.end_requested:
                return s.deadline_at.timestamp()
            if room.status != "ended" and not room.end_requested:
                room.end_requested, room.end_requested_at = "deadline", clock.now()
            db.commit()
            return None

    async def event(self, kind: str, data: dict) -> None:
        await asyncio.to_thread(self._event, kind, data)

    def _event(self, kind: str, data: dict) -> None:
        with SessionLocal() as db:
            room = db.get(LiveInterviewRoom, self.room_id, with_for_update=True)
            room.events = [*room.events[-49:], {"kind": kind, "at": clock.now().isoformat(),
                                                **{k: v for k, v in data.items() if isinstance(v, (str, int, float, bool))}}]
            if kind == "candidate_joined" and room.status == "claimed":
                room.status = "active"
            db.commit()

    async def finish(self, reason: str, summary: dict) -> None:
        if self.finished:
            return
        await asyncio.to_thread(self._finish, reason, summary)

    def _finish(self, reason: str, summary: dict) -> None:
        with SessionLocal() as db:
            s = db.get(InterviewSession, self.session_id, with_for_update=True)
            room = db.get(LiveInterviewRoom, self.room_id, with_for_update=True)
            # A technical ending found by the agent (e.g. the last answer could not be saved) outranks the request
            # that started the end, so ops see it flagged.
            reason = reason if reason in live.TECHNICAL_ENDINGS else (room.end_requested or reason)
            if reason == "candidate_never_joined":
                reason = "abandoned"
            live._close_room(room)
            summary = {**summary, "model": self.model, "prompt_version": PROMPT_VERSION,
                       "providers": {"transport": "daily", "stt": "deepgram", "tts": "deepgram", "llm": "openrouter"}}
            live.finalise(db, s, reason, room=room, telemetry=summary)
            db.commit()
        self.finished = True
        tokens = summary.get("llm_tokens") or {}
        if tokens.get("calls"):
            try:
                self._record_usage(tokens)
            except Exception as exc:  # noqa: BLE001 - usage reporting never undoes or repeats a completed call
                logger.warning(f"Recording live interview usage failed: {type(exc).__name__}")

    def _record_usage(self, tokens: dict) -> None:
        ai_usage.record(None, "live_interview", PROMPT_VERSION, self.model,
                        {"provider": "openrouter", "prompt_tokens": tokens.get("prompt"),
                         "completion_tokens": tokens.get("completion"), "total_tokens": tokens.get("total")},
                        subject_type="interview", subject_id=self.session_id)


def claim(n: int) -> list[uuid.UUID]:
    if n <= 0:
        return []
    with SessionLocal() as db:
        rows = db.scalars(select(LiveInterviewRoom).where(LiveInterviewRoom.status == "requested",
                                                          LiveInterviewRoom.transport == "daily")
                          .order_by(LiveInterviewRoom.created_at).limit(n).with_for_update(skip_locked=True)).all()
        for r in rows:
            r.status, r.agent_id, r.lease_until = "claimed", AGENT_ID, clock.now() + timedelta(seconds=live.LEASE_SECONDS)
        db.commit()
        return [r.id for r in rows]


def renew(room_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[float | None, str | None]]:
    """Renew leases; return each room's current deadline (unix) and any outside stop reason."""
    out = {}
    with SessionLocal() as db:
        for rid in room_ids:
            room = db.get(LiveInterviewRoom, rid, with_for_update=True)
            if room is None:
                continue
            s = db.get(InterviewSession, room.session_id)
            if room.status != "ended":
                room.lease_until = clock.now() + timedelta(seconds=live.LEASE_SECONDS)
            stop = room.end_requested or ("ended" if room.status == "ended" else None) or \
                (s.status if s.status not in ("in_progress",) else None)
            out[rid] = (s.deadline_at.timestamp() if s.deadline_at else None, stop)
        db.commit()
    return out


def sweep() -> None:
    with SessionLocal() as db:
        live.sweep(db)
        db.commit()


def heartbeat(capacity: int, running: int) -> None:
    """Report this agent as available (only called while its configuration is complete)."""
    with SessionLocal() as db:
        row = db.get(LiveAgentHeartbeat, AGENT_ID, with_for_update=True)
        if row is None:
            row = LiveAgentHeartbeat(agent_id=AGENT_ID, capacity=capacity, running=running, seen_at=clock.now())
            db.add(row)
        row.seen_at, row.capacity, row.running = clock.now(), capacity, running
        db.commit()


def retire() -> None:
    with SessionLocal() as db:
        row = db.get(LiveAgentHeartbeat, AGENT_ID)
        if row is not None:
            db.delete(row)
            db.commit()
