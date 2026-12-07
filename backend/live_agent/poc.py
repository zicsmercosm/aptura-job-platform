"""Milestone 1 proof of concept: one synthetic live interview, no database.

    python -m live_agent.poc --minutes 4

Creates a private Daily room with two short-lived, room-scoped tokens (candidate and agent), prints the candidate's
join link, runs the interviewer until the call ends, writes the transcript and telemetry to a local JSONL file, and
deletes the room. Synthetic questions only. Needs DAILY_API_KEY, DEEPGRAM_API_KEY and OPENROUTER_API_KEY.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import sys
import time
from pathlib import Path

from app.core.config import get_settings
from app.integrations.ai.openrouter_provider import provider_prefs
from app.integrations.live.daily import DailyClient
from live_agent.pipeline import CallConfig, run_call
from live_agent.plan import Director, synthetic_plan


class FileRecorder:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _write(self, row: dict):
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, default=str) + "\n")

    async def segment(self, seg: dict) -> None:
        self._write({"type": "segment", **seg})
        who = "AI " if seg["speaker"] == "interviewer" else "YOU"
        flag = " (uncertain transcript)" if seg.get("uncertain") else ""
        print(f"[{time.strftime('%H:%M:%S')}] {who} [{seg['kind']}]{flag}: {seg['text']}", flush=True)

    async def event(self, kind: str, data: dict) -> None:
        self._write({"type": "event", "kind": kind, "at": time.time(), **data})
        print(f"[{time.strftime('%H:%M:%S')}] event {kind} {data}", flush=True)

    async def finish(self, reason: str, summary: dict) -> None:
        self._write({"type": "finish", "reason": reason, **summary})
        print(json.dumps({"reason": reason, **summary}, indent=2, default=str), flush=True)


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=4.0, help="interview length (the server deadline)")
    ap.add_argument("--join-wait", type=int, default=240, help="seconds to wait for the candidate to join")
    ap.add_argument("--out", default="live-poc-transcripts")
    args = ap.parse_args()

    s = get_settings()
    missing = [n for n, v in (("DAILY_API_KEY", s.daily_api_key), ("DEEPGRAM_API_KEY", s.deepgram_api_key),
                              ("OPENROUTER_API_KEY", s.openrouter_api_key)) if not v]
    if missing:
        print(f"Missing: {', '.join(missing)} (add them to .env; never commit them)", file=sys.stderr)
        return 2

    duration = int(args.minutes * 60)
    room_name = f"poc-{secrets.token_hex(6)}"
    candidate_id = f"poc-candidate-{secrets.token_hex(4)}"
    with DailyClient() as daily:
        # The interview clock starts when the candidate joins in the full flow; here the window covers the join wait.
        deadline_backstop = int(time.time()) + args.join_wait + duration + 30
        room = daily.create_room(room_name, deadline_backstop)
        cand = daily.create_token(room.name, user_id=candidate_id, user_name="Synthetic candidate",
                                  expires_at=deadline_backstop)
        bot = daily.create_token(room.name, user_id="aptura-ai-interviewer", user_name="Aptura AI interviewer",
                                 expires_at=deadline_backstop)
        print("\nOpen this link in Chrome on this machine and allow the microphone:\n")
        print(f"    {room.url}?t={cand}\n", flush=True)
        out = Path(args.out) / f"{room_name}.jsonl"
        plan = synthetic_plan(duration)
        director = Director(plan, deadline=time.time() + args.join_wait + duration)
        rec = FileRecorder(out)
        cfg = CallConfig(
            room_url=room.url, bot_token=bot, candidate_user_id=candidate_id, deadline=director.deadline,
            openrouter_api_key=s.openrouter_api_key.get_secret_value(),
            deepgram_api_key=s.deepgram_api_key.get_secret_value(),
            llm_model=s.resolved_model("live_interview") if s.resolved_llm_provider == "openrouter" else "anthropic/claude-haiku-5.5",
            provider_prefs=provider_prefs(structured=False),
            stt_model=s.live_interview_stt_model, stt_language=s.live_interview_stt_language,
            tts_voice=s.live_interview_tts_voice or "aura-2-helena-en", mip_opt_out=s.deepgram_mip_opt_out,
            max_output_tokens=s.live_interview_max_output_tokens, reasoning_effort=s.openrouter_reasoning_effort,
            join_grace_seconds=args.join_wait,
        )

        # In the PoC the deadline counts from the candidate joining, like the real flow.
        orig_opening = director.opening

        def opening_resets_clock():
            director.deadline = time.time() + duration
            cfg.deadline = director.deadline
            return orig_opening()
        director.opening = opening_resets_clock  # type: ignore[method-assign]

        try:
            reason = await run_call(cfg, director, rec)
        finally:
            daily.delete_room(room.name)
            print(f"Room deleted. Transcript: {out}", flush=True)
    return 0 if reason in ("completed", "deadline", "candidate_left") else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
