"""The live interviewer's turn-taking (InterviewDirector), driven with scripted turns and no providers. Needs the
live agent's dependencies (requirements-live.txt); skipped where Pipecat is not installed (the api/worker image)."""
from __future__ import annotations

import asyncio
import time

import pytest

pytest.importorskip("pipecat")

from pipecat.frames.frames import LLMContextFrame, TTSSpeakFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame  # noqa: E402
from pipecat.processors.aggregators.llm_context import LLMContext  # noqa: E402
from pipecat.processors.frame_processor import FrameDirection  # noqa: E402

from live_agent.pipeline import ConfidenceTracker, InterviewDirector  # noqa: E402
from live_agent.plan import Director, synthetic_plan  # noqa: E402

LONG = ("I compare actual spending with the approved monthly budget, split the variance into price, volume and timing, "
        "and agree the owner and the fix with the budget holder.")
SHORT = "I would check the invoices first."


class Recorder:
    def __init__(self, fail: bool = False):
        self.rows: dict[int, dict] = {}
        self.fail = fail

    async def segment(self, seg: dict) -> bool:
        if self.fail and seg.get("speaker") == "candidate":
            raise RuntimeError("database down")
        self.rows[seg["seq"]] = dict(seg)
        return True

    def candidate(self, kind: str | None = None) -> list[dict]:
        return [r for _, r in sorted(self.rows.items()) if r["speaker"] == "candidate" and (kind is None or r["kind"] == kind)]


class Call:
    """One InterviewDirector with the opening already delivered; `say` adds a candidate turn."""

    def __init__(self, monkeypatch, deadline_in: float = 600, recorder: Recorder | None = None):
        for name in ("HOLD_SHORT_SECONDS", "HOLD_SECONDS", "HOLD_UNFINISHED_SECONDS", "NO_TURN_FALLBACK_SECONDS"):
            monkeypatch.setattr(InterviewDirector, name, 0.01)
        self.director = Director(synthetic_plan(600), deadline=time.time() + deadline_in)
        self.rec = recorder or Recorder()
        self.p = InterviewDirector(self.director, self.rec, ConfidenceTracker())
        self.out: list = []

        async def push(frame, direction=FrameDirection.DOWNSTREAM):
            self.out.append(frame)
        self.p.push_frame = push
        self.messages: list[dict] = []

    async def start(self):
        self.p.pending = self.director.opening()
        await self._context()
        self.p.delivered(interrupted=False)

    async def _context(self):
        ctx = LLMContext()
        ctx.set_messages([{"role": "user", "content": ""}, *self.messages])  # the context only grows, as in a call
        await self.p.process_frame(LLMContextFrame(context=ctx), FrameDirection.DOWNSTREAM)

    async def say(self, text: str, settle: float = 0.05):
        await self.p.process_frame(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await self.p.process_frame(UserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        self.messages.append({"role": "user", "content": text})
        await self._context()
        await asyncio.sleep(settle)

    def spoken(self) -> list[str]:
        return [f.text for f in self.out if isinstance(f, TTSSpeakFrame)]


def run(coro):
    return asyncio.run(coro)


def test_a_repeat_request_after_an_answer_keeps_the_answer_row(monkeypatch):
    async def go():
        c = Call(monkeypatch)
        await c.start()
        await c.say(LONG)  # decided: a follow-up is sent but not yet heard (undelivered)
        await c.say("Could you repeat that?")
        answers, remarks = c.rec.candidate("answer"), c.rec.candidate("remark")
        assert [a["text"] for a in answers] == [LONG] and answers[0]["question_id"] == "q1"
        assert [r["text"] for r in remarks] == ["Could you repeat that?"]
        assert remarks[0]["seq"] != answers[0]["seq"]
        assert "Here is the question again" in c.spoken()[-1]
    run(go())


def test_a_held_answer_is_saved_as_an_answer_before_the_repeat_request(monkeypatch):
    async def go():
        c = Call(monkeypatch)
        await c.start()
        await c.say(SHORT, settle=0)  # still held (not decided yet)
        await c.say("Repeat, please.")
        assert [a["text"] for a in c.rec.candidate("answer")] == [SHORT]
        assert [r["text"] for r in c.rec.candidate("remark")] == ["Repeat, please."]
    run(go())


def test_an_answer_that_mentions_repeating_is_an_answer(monkeypatch):
    async def go():
        c = Call(monkeypatch)
        await c.start()
        await c.say("I repeat the reconciliation every month and cannot understand a variance until it ties out.")
        assert len(c.rec.candidate("answer")) == 1 and not c.rec.candidate("remark")
    run(go())


def test_speech_finished_before_the_deadline_is_saved_even_if_processed_after_it(monkeypatch):
    async def go():
        c = Call(monkeypatch, deadline_in=0.3)
        await c.start()
        await c.p.process_frame(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await c.p.process_frame(UserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)  # spoken before the deadline
        await asyncio.sleep(0.4)
        c.p.accepting = False  # the deadline watcher closed answers; the transcript only arrives now
        c.messages.append({"role": "user", "content": "And the last step is a monthly review."})
        await c._context()
        [row] = c.rec.candidate("answer")
        assert row["text"].endswith("monthly review.") and row["ended_at"] <= c.director.deadline
    run(go())


def test_an_on_time_turn_is_saved_when_new_speech_starts_before_its_transcript(monkeypatch):
    async def go():
        c = Call(monkeypatch, deadline_in=0.3)
        await c.start()
        await c.p.process_frame(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await c.p.process_frame(UserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)  # spoken before the deadline
        await asyncio.sleep(0.4)
        c.p.accepting = False
        await c.p.process_frame(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)  # talking again after it
        c.messages.append({"role": "user", "content": "And the last step is a monthly review."})
        await c._context()  # the earlier turn's transcript arrives only now
        [row] = c.rec.candidate("answer")
        assert row["text"].endswith("monthly review.") and row["ended_at"] <= c.director.deadline
    run(go())


def test_a_late_turn_whose_transcript_precedes_its_stop_is_not_saved_with_an_earlier_stop(monkeypatch):
    async def go():
        c = Call(monkeypatch, deadline_in=0.3)
        await c.start()
        await c.say(LONG)  # an on-time answer: its stop and transcript are paired
        await asyncio.sleep(0.4)
        c.p.accepting = False
        before = [r["text"] for r in c.rec.candidate()]
        await c.p.process_frame(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)  # a new turn, after time-up
        c.messages.append({"role": "user", "content": "One more thing I wanted to add after the time ran out."})
        await c._context()  # its transcript arrives before its own stop
        await c.p.process_frame(UserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        assert [r["text"] for r in c.rec.candidate()] == before
    run(go())


def test_a_noise_turn_without_a_transcript_cannot_vouch_for_later_speech(monkeypatch):
    async def go():
        c = Call(monkeypatch, deadline_in=0.3)
        await c.start()
        await c.p.process_frame(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)  # noise: no transcript follows
        await c.p.process_frame(UserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(0.4)
        c.p.accepting = False
        await c.p.process_frame(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)  # real speech after time-up
        c.p.conf.first_at = time.time()  # its first words are transcribed while the turn is still in progress
        c.messages.append({"role": "user", "content": "One more thing I wanted to add after the time ran out."})
        await c._context()
        await c.p.process_frame(UserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        assert not c.rec.candidate()
    run(go())


def test_a_step_sent_without_a_new_transcript_does_not_consume_a_pending_turn(monkeypatch):
    async def go():
        c = Call(monkeypatch, deadline_in=0.3)
        await c.start()
        await c.say(LONG)  # an earlier answer, already handled
        await c.p.process_frame(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)  # an on-time turn
        await c.p.process_frame(UserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        c.p.pending = c.director.opening()  # a step goes out on a context with no new candidate message
        await c._context()
        await asyncio.sleep(0.4)
        c.p.accepting = False
        await c.p.process_frame(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)  # speaking again after it
        c.messages.append({"role": "user", "content": "And the last step is a monthly review."})
        await c._context()  # the on-time turn's transcript arrives only now
        row = c.rec.candidate("answer")[-1]
        assert row["text"].endswith("monthly review.") and row["ended_at"] <= c.director.deadline
    run(go())


def test_speech_after_the_deadline_is_not_saved(monkeypatch):
    async def go():
        c = Call(monkeypatch, deadline_in=0.1)
        await c.start()
        await asyncio.sleep(0.2)
        c.p.accepting = False
        await c.say("This was said after time ran out.")
        assert not c.rec.candidate()
    run(go())


def test_a_late_continuation_is_saved_under_the_question_it_answers(monkeypatch):
    async def go():
        c = Call(monkeypatch)
        await c.start()
        await c.say(SHORT)  # too short for a follow-up: the interviewer moves to q2 (not yet heard)
        assert c.director.current.id == "q2"
        await c.p.process_frame(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await c.p.process_frame(UserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        c.p.accepting = False  # the call ends before the continuation's transcript arrives
        c.messages.append({"role": "user", "content": "and then the contracts."})
        await c._context()
        rows = c.rec.candidate("answer")
        assert len(rows) == 1 and rows[0]["question_id"] == "q1" and rows[0]["text"] == f"{SHORT} and then the contracts."
    run(go())


def test_a_failed_save_of_the_held_answer_is_raised_to_the_caller(monkeypatch):
    async def go():
        c = Call(monkeypatch, recorder=Recorder(fail=True))
        await c.start()
        c.p.held, c.p.answer = True, "Unsaved words."
        with pytest.raises(RuntimeError):
            await c.p.flush_answer()  # end() turns this into the answer_save_failed technical ending
    run(go())
