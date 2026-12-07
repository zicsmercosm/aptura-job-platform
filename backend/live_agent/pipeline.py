"""One live interview call: Daily transport, Deepgram STT, the interviewer LLM through OpenRouter, Deepgram TTS.

Video is never received by the agent (video_in is off) and nothing is recorded. The server's deadline is enforced
here (warning at one minute, hard stop at zero) and again by Daily (the room and the candidate's token expire, and
eject, just after the deadline), so neither the browser nor the model controls time.
"""
from __future__ import annotations

import asyncio
import collections
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    EndFrame,
    ErrorFrame,
    Frame,
    LLMContextFrame,
    LLMRunFrame,
    MetricsFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.metrics.metrics import LLMUsageMetricsData, TTFBMetricsData
from pipecat.observers.base_observer import BaseObserver, FramePushed
from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker, ProcessorUnusablePolicy
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair, LLMUserAggregatorParams
from pipecat.turns.user_mute.mute_until_first_bot_complete_user_mute_strategy import MuteUntilFirstBotCompleteUserMuteStrategy
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.processors.frameworks.rtvi.frames import RTVIServerMessageFrame
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.services.deepgram.tts import DeepgramTTSService
from pipecat.services.openrouter.llm import OpenRouterLLMService
from pipecat.transports.daily.transport import DailyParams, DailyTransport
from pipecat.workers.runner import WorkerRunner

from live_agent.plan import HISTORY_MESSAGES, PROMPT_VERSION, TIMEOUT_TEXT, Director, Step, _asks_for_repeat, warning_text

LOW_CONFIDENCE = 0.75


class Recorder(Protocol):
    """Where the call's transcript and telemetry go (the database in the agent service, a file in the PoC).
    Called progressively: every finished segment is saved as soon as it exists."""
    async def segment(self, seg: dict) -> bool | None: ...
    async def event(self, kind: str, data: dict) -> None: ...
    async def finish(self, reason: str, summary: dict) -> None: ...


@dataclass
class CallConfig:
    room_url: str
    bot_token: str
    candidate_user_id: str
    deadline: float
    openrouter_api_key: str
    deepgram_api_key: str
    llm_model: str
    provider_prefs: dict
    stt_model: str = "nova-3-general"
    stt_language: str = "en"
    tts_voice: str = "aura-2-helena-en"
    mip_opt_out: bool = True
    max_output_tokens: int = 300
    reasoning_effort: str | None = None
    reconnect_grace_seconds: int = 90
    join_grace_seconds: int = 300
    ready_timeout_seconds: float = 4.0
    stop: asyncio.Event | None = None  # set by the agent service to end the call from outside
    stop_reason: str | None = None


def _confidence(result: Any) -> float | None:
    try:
        alt = result.channel.alternatives[0]
        return float(alt.confidence)
    except Exception:  # noqa: BLE001 - provider object shapes vary between SDK versions
        try:
            return float(result["channel"]["alternatives"][0]["confidence"])
        except Exception:  # noqa: BLE001
            return None


class ConfidenceTracker(FrameProcessor):
    """Collects Deepgram's confidence for each final transcript, so uncertain segments are flagged for reviewers."""
    def __init__(self):
        super().__init__()
        self.values: list[float] = []
        self.first_at: float | None = None

    def take(self) -> tuple[float | None, float | None]:
        vals, first = self.values, self.first_at
        self.values, self.first_at = [], None
        return (min(vals) if vals else None), first

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            if self.first_at is None:
                self.first_at = time.time()
            c = _confidence(getattr(frame, "result", None))
            if c is not None:
                self.values.append(c)
        await self.push_frame(frame, direction)


class InterviewDirector(FrameProcessor):
    """Sits between the user aggregator and the LLM. For every inference it decides the step (Director), records the
    candidate's answer, and sends the model a fresh, short context: the rules, the step and the last few messages.

    One answer can arrive in several user turns (the candidate pauses, or talks over the interviewer). Fragments are
    joined into one answer: a step the candidate never heard in full is undone and decided again with the whole
    answer, and a very short fragment waits briefly for the rest before the interviewer replies."""
    # Before moving on, wait for extra silence after the end of the candidate's turn, longer for short answers, so a
    # thinking pause is not taken as the end of an answer. Any new speech restarts the wait.
    SHORT_ANSWER_WORDS = 20
    HOLD_SHORT_SECONDS = 2.0
    HOLD_SECONDS = 1.4
    # An answer that stops mid-sentence ("...and declining and not", "like,") is usually a pause to think.
    HOLD_UNFINISHED_SECONDS = 2.6
    NO_TURN_FALLBACK_SECONDS = 5.0

    def __init__(self, director: Director, recorder: Recorder, confidence: ConfidenceTracker):
        super().__init__()
        self.d = director
        self.rec = recorder
        self.conf = confidence
        self.pending: Step | None = None
        self.current_step: Step | None = None
        self.accepting = True
        self.seq = 0
        self.consumed_user = 0
        self.answer = ""            # the candidate's answer so far for the current step
        self.answer_seq: int | None = None
        self.talked_over: Step | None = None
        self.user_speaking = False
        self.answer_started: float | None = None
        self.answer_ended: float | None = None  # when the candidate's latest fragment ended (not when it is saved)
        self.speech_ended: float | None = None  # when voice activity last stopped: the spoken end of their turn
        # Voice-activity turns not yet matched to a transcript, as [start, stop or None while in progress]. A
        # transcript belongs to the latest turn that started before its first words were transcribed; older
        # unmatched turns (noise with no transcript) are dropped, so their stops can't vouch for later speech.
        self.turns: collections.deque[list] = collections.deque(maxlen=16)
        self.answer_conf: float | None = None
        self.undelivered: tuple | None = None  # snapshot to restore while the last decided step is unheard
        self.held = False
        self.held_frame: LLMContextFrame | None = None
        self.interrupted_question = None
        self.hold_task: asyncio.Task | None = None

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def delivered(self, interrupted: bool):
        """The interviewer finished speaking a step. An interrupted step stays undone-able, and an interrupted
        question is remembered so it can be asked again if the candidate did not hear it."""
        step = self.current_step
        self.interrupted_question = (step.question if interrupted and step and step.question
                                     and step.kind in ("intro", "question", "clarify", "resume") else None)
        if not interrupted:
            self.undelivered = None
            self.answer, self.answer_seq, self.answer_started, self.answer_conf = "", None, None, None

    def _cancel_hold(self):
        if self.hold_task:
            self.hold_task.cancel()
            self.hold_task = None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, UserStartedSpeakingFrame):
            # They are still answering: the held fragment joins the next one. Nothing is decided while they speak.
            self.user_speaking = True
            self.turns.append([time.time(), None])
            if self.held:
                self._cancel_hold()
        elif isinstance(frame, UserStoppedSpeakingFrame):
            self.user_speaking = False
            self.speech_ended = time.time()
            if self.turns and self.turns[-1][1] is None:
                self.turns[-1][1] = self.speech_ended  # else the turn was already matched while still in progress
            if self.held and self.hold_task is None and self.held_frame is not None:
                # If their next turn never arrives (it was noise), answer the held turn after a pause, so the
                # interviewer never stalls. A new turn replaces this timer.
                self.hold_task = asyncio.create_task(self._release(self.held_frame, FrameDirection.DOWNSTREAM,
                                                                   self.NO_TURN_FALLBACK_SECONDS))
        if not (isinstance(frame, LLMContextFrame) and direction == FrameDirection.DOWNSTREAM):
            await self.push_frame(frame, direction)
            return
        if getattr(frame, "speculation", False):
            return  # never speculate: every turn goes through the director
        if self.pending is not None:
            step, self.pending = self.pending, None
            if _has_new_user(frame.context, self.consumed_user) and _new_user_text(frame.context, self.consumed_user).strip():
                self._turn_stop(self.conf.first_at)
            self.consumed_user = _user_count(frame.context)
            self.undelivered = None
            await self._send(step, frame.context, direction)
            return
        if not self.accepting:
            await self._late_fragment(frame)
            return
        fragment = _new_user_text(frame.context, self.consumed_user)
        new_turn = _has_new_user(frame.context, self.consumed_user)
        self.consumed_user = _user_count(frame.context)
        self.answer_ended = self._spoken_end()
        low, started = self.conf.take()
        if new_turn and fragment.strip():
            self._turn_stop(started)  # keeps transcripts and turns paired; timing before the deadline is unchanged
        missed = self.interrupted_question
        if missed is not None and not self.held:
            self.interrupted_question = None
            # They talked over a question. A short remark ("sorry, you cut off") means they did not hear it: ask it
            # again. A long turn means they were still answering the previous question: handled below.
            if len(fragment.split()) < self.SHORT_ANSWER_WORDS or _asks_for_repeat(fragment) or self.undelivered is None:
                if self.undelivered is not None:
                    self.d.restore(self.undelivered)
                    self.undelivered = None
                    self.d.index = next(i for i, q in enumerate(self.d.plan.asked_questions) if q.id == missed.id)
                    self.d.followups_on_current = 0
                await self.rec.segment({"seq": self.next_seq(), "speaker": "candidate", "kind": "remark",
                                        "question_id": missed.id, "text": fragment, "started_at": started,
                                        "ended_at": time.time(), "stt_confidence": low,
                                        "uncertain": low is not None and low < LOW_CONFIDENCE})
                self.answer, self.answer_seq, self.answer_started, self.answer_conf = "", None, None, None
                self._cancel_hold()
                await self._send(self.d.reask(missed), frame.context, direction)
                return
        if _asks_for_repeat(fragment):
            await self._repeat_request(fragment, started, low, frame, direction)
            return
        continuing = self.undelivered is not None or self.held
        if self.undelivered is not None:
            self.d.restore(self.undelivered)
            self.undelivered = None
            # They were still answering when the next step started: it was cut off and is decided again, worded so
            # it never sounds like an unexplained repeat.
            self.talked_over = self.current_step
        if continuing and self.answer:
            self.answer = f"{self.answer} {fragment}".strip()
        else:
            self.answer, self.answer_seq, self.answer_started, self.answer_conf = fragment, None, started, None
        if low is not None:
            self.answer_conf = low if self.answer_conf is None else min(self.answer_conf, low)
        self._cancel_hold()
        words = len(self.answer.split())
        if self.d.closing:
            await self._decide(frame, direction)
            return
        wait = (self.HOLD_UNFINISHED_SECONDS if _unfinished(self.answer)
                else self.HOLD_SHORT_SECONDS if words < self.SHORT_ANSWER_WORDS else self.HOLD_SECONDS)
        self.held, self.held_frame = True, frame
        self.hold_task = asyncio.create_task(self._release(frame, direction, wait))

    async def _release(self, frame: LLMContextFrame, direction: FrameDirection, wait: float):
        await asyncio.sleep(wait)
        self.hold_task = None
        if self.user_speaking or not self.held:
            return  # never decide while they are talking; their stop (or next turn) re-arms the decision
        if self.accepting:
            await self._decide(frame, direction)

    def _spoken_end(self) -> float:
        """When the turn was spoken: the last voice-activity stop if it belongs to this turn, else now. Transcription
        lags speech, so processing time would push answers given just before the deadline past it."""
        now = time.time()
        if self.user_speaking or self.speech_ended is None:
            return now  # they are speaking again: the stop we saw belongs to an earlier turn
        return self.speech_ended

    def _turn_stop(self, transcribed_at: float | None) -> float | None:
        """The stop time of the voice-activity turn this transcript came from: the latest unmatched turn that started
        before its first words were transcribed (the oldest one when that time is unknown). None while that turn is
        still in progress. That turn and any older unmatched ones are consumed."""
        if not self.turns:
            return None if self.user_speaking else self.speech_ended
        idx = 0
        if transcribed_at is not None:
            for i, (began, _) in enumerate(self.turns):
                if began <= transcribed_at:
                    idx = i
        stop = self.turns[idx][1]
        for _ in range(idx + 1):
            self.turns.popleft()
        return stop

    async def _late_fragment(self, frame: LLMContextFrame):
        """A turn processed after the interviewer stopped accepting answers (deadline or end of call). It is saved if
        it was spoken before the deadline; nothing more is said."""
        fragment = _new_user_text(frame.context, self.consumed_user)
        new_turn = _has_new_user(frame.context, self.consumed_user)
        self.consumed_user = _user_count(frame.context)
        low, started = self.conf.take()
        if not new_turn:
            return  # nothing new was said (a repeated context)
        # The stop of the turn this transcript came from, not simply the latest one: an on-time turn whose transcript
        # arrives after a new turn has started still counts, and a turn still in progress past the deadline doesn't.
        stop = self._turn_stop(started) if fragment.strip() else None
        spoken = stop if stop is not None else time.time()
        if not fragment.strip() or spoken > self.d.deadline or _asks_for_repeat(fragment):
            return
        self.answer = f"{self.answer} {fragment}".strip() if (self.held or self.undelivered is not None) and self.answer else fragment
        if not (self.held or self.undelivered is not None):
            self.answer_seq, self.answer_started = None, started
        self.answer_ended = spoken
        if low is not None:
            self.answer_conf = low if self.answer_conf is None else min(self.answer_conf, low)
        self.held, self.held_frame = False, None
        if self.undelivered is not None:
            # It continues the answer to the question before the undelivered step: save it under that question.
            self.d.restore(self.undelivered)
            self.undelivered = None
        await self._save_answer()

    async def _repeat_request(self, fragment: str, started, low, frame: LLMContextFrame, direction: FrameDirection):
        """'Could you repeat that?' is a remark with its own transcript row, never merged into (or replacing) the
        answer: an answer they already gave keeps its row, and a held answer is saved as an answer first."""
        self._cancel_hold()
        if self.held and self.answer:
            await self._save_answer()
        self.held, self.held_frame = False, None
        # The step they asked about stays decided; it is repeated as a clarification, never undone.
        self.undelivered, self.talked_over = None, None
        q = self.d.current
        await self.rec.segment({"seq": self.next_seq(), "speaker": "candidate", "kind": "remark",
                                "question_id": q.id if q else None, "text": fragment, "started_at": started,
                                "ended_at": self.answer_ended, "stt_confidence": low,
                                "uncertain": low is not None and low < LOW_CONFIDENCE})
        self.answer, self.answer_seq, self.answer_started, self.answer_conf = "", None, None, None
        step = self.d.after_answer(fragment)
        if step.kind == "timeout":
            return
        await self._send(step, frame.context, direction)

    async def flush_answer(self):
        """The call is ending while an answer is held: save it (nothing more is said)."""
        self._cancel_hold()
        if self.held and self.answer:
            self.held, self.held_frame = False, None
            await self._save_answer()

    async def _decide(self, frame: LLMContextFrame, direction: FrameDirection):
        self.held, self.held_frame = False, None
        await self._save_answer()
        snap = self.d.snapshot()
        talked_over, self.talked_over = self.talked_over, None
        step = (self.d.after_continuation(self.answer, talked_over) if talked_over is not None
                else self.d.after_answer(self.answer))
        if step.kind == "timeout":
            return
        self.undelivered = snap
        await self._send(step, frame.context, direction)

    async def _save_answer(self, kind: str = "answer"):
        """Raises if the recorder fails: the caller decides what a lost answer means."""
        q = self.d.current
        if self.answer_seq is None:
            self.answer_seq = self.next_seq()
        await self.rec.segment({
            "seq": self.answer_seq, "speaker": "candidate", "kind": kind,
            "question_id": q.id if q else None, "text": self.answer,
            "started_at": self.answer_started, "ended_at": self.answer_ended or time.time(),
            "stt_confidence": self.answer_conf,
            "uncertain": self.answer_conf is not None and self.answer_conf < LOW_CONFIDENCE,
        })

    async def _send(self, step: Step, context: LLMContext, direction: FrameDirection):
        self.current_step = step
        await self._announce(step)
        if step.say:
            # Fixed wording (disclosure, approved questions, repeats, close): spoken directly, no model call.
            await self.push_frame(TTSSpeakFrame(step.say), direction)
            return
        ctx = LLMContext()
        history = [m for m in context.messages if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
        history = _merge_roles(history)[-HISTORY_MESSAGES:]
        if history and history[0].get("role") != "user":
            history.insert(0, {"role": "user", "content": "[Earlier part of the interview omitted.]"})
        if not history or history[-1].get("role") != "user":
            history.append({"role": "user", "content": "[The candidate is listening. Continue with your step.]"})
        ctx.set_messages([{"role": "system", "content": self.d.system_prompt(step)}, *history])
        await self.push_frame(LLMContextFrame(context=ctx), direction)

    async def _announce(self, step: Step):
        q = step.question
        await self.push_frame(RTVIServerMessageFrame(data={
            "type": "interview_step", "kind": step.kind,
            "question": q.prompt if q and step.kind in ("intro", "question", "clarify", "resume") else None,
            "question_number": self.d.index + 1, "question_total": len(self.d.plan.asked_questions),
        }))


_TRAILING_FILLER = re.compile(r"\b(and|but|so|or|because|like|um+|uh+|er+|the|a|an|to|of|with|which|that|is|was)[,.]?$", re.I)


def _unfinished(text: str) -> bool:
    """Heuristic: the transcript stops mid-sentence (no closing punctuation, or a trailing connective or filler)."""
    t = text.strip()
    if not t:
        return False
    return t[-1] not in ".?!" or bool(_TRAILING_FILLER.search(t))


def _text(m: dict) -> str:
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return ""


def _user_count(context: LLMContext) -> int:
    return sum(1 for m in context.messages if isinstance(m, dict) and m.get("role") == "user")


def _has_new_user(context: LLMContext, consumed: int) -> bool:
    return _user_count(context) > consumed


def _new_user_text(context: LLMContext, consumed: int) -> str:
    users = [_text(m) for m in context.messages if isinstance(m, dict) and m.get("role") == "user"]
    new = users[consumed:] or users[-1:]
    return " ".join(t.strip() for t in new if t.strip())


def _merge_roles(history: list[dict]) -> list[dict]:
    """Join consecutive messages of one role (fragments, interrupted replies) and drop empty ones."""
    out: list[dict] = []
    for m in history:
        t = _text(m).strip()
        if not t:
            continue
        if out and out[-1]["role"] == m["role"]:
            out[-1] = {"role": m["role"], "content": f"{out[-1]['content']} {t}"}
        else:
            out.append({"role": m["role"], "content": t})
    return out


class Telemetry(BaseObserver):
    """LLM tokens, per-service time to first byte and provider errors, deduplicated by frame."""
    def __init__(self, recorder: Recorder):
        super().__init__()
        self.rec = recorder
        self.tokens = {"prompt": 0, "completion": 0, "total": 0, "calls": 0}
        self.ttfb: dict[str, list[float]] = {}
        self.errors: list[dict] = []
        self.latencies: list[float] = []
        self.bot_speaking = False

    async def on_push_frame(self, data: FramePushed):
        f = data.frame
        if not getattr(data, "first_push", True):
            return
        if isinstance(f, MetricsFrame):
            for m in f.data:
                if isinstance(m, LLMUsageMetricsData):
                    self.tokens["prompt"] += m.value.prompt_tokens
                    self.tokens["completion"] += m.value.completion_tokens
                    self.tokens["total"] += m.value.total_tokens
                    self.tokens["calls"] += 1
                elif isinstance(m, TTFBMetricsData) and m.value > 0:
                    self.ttfb.setdefault(_service_kind(m.processor), []).append(round(m.value, 3))
        elif isinstance(f, ErrorFrame):
            err = {"service": _service_kind(str(getattr(f, "processor", "") or "")), "fatal": bool(getattr(f, "fatal", False)),
                   "category": str(getattr(f, "category", "") or ""), "at": time.time()}
            self.errors.append(err)
            await self.rec.event("provider_error", err)
        elif isinstance(f, BotStartedSpeakingFrame):
            self.bot_speaking = True
        elif isinstance(f, BotStoppedSpeakingFrame):
            self.bot_speaking = False

    def summary(self) -> dict:
        def stats(v: list[float]) -> dict:
            if not v:
                return {}
            s = sorted(v)
            return {"n": len(s), "p50": s[len(s) // 2], "max": s[-1]}
        return {"llm_tokens": self.tokens, "ttfb": {k: stats(v) for k, v in self.ttfb.items()},
                "response_latency": stats(self.latencies), "errors": self.errors[-20:]}


def _service_kind(name: str) -> str:
    n = name.lower()
    return "stt" if "stt" in n else "tts" if "tts" in n else "llm" if "llm" in n or "openrouter" in n else "other"


async def run_call(cfg: CallConfig, director: Director, recorder: Recorder) -> str:
    """Run one interview call until it ends. Returns the termination reason."""
    transport = DailyTransport(cfg.room_url, cfg.bot_token, "Aptura AI interviewer", DailyParams(
        audio_in_enabled=True, audio_out_enabled=True,
        video_in_enabled=False, camera_out_enabled=False, video_out_enabled=False,  # no camera frames ever reach the agent
        transcription_enabled=False,
    ))
    stt = DeepgramSTTService(api_key=cfg.deepgram_api_key, mip_opt_out=cfg.mip_opt_out,
                             settings=DeepgramSTTService.Settings(model=cfg.stt_model, language=cfg.stt_language,
                                                                  smart_format=True, punctuate=True))
    tts = DeepgramTTSService(api_key=cfg.deepgram_api_key, mip_opt_out=cfg.mip_opt_out,
                             settings=DeepgramTTSService.Settings(voice=cfg.tts_voice))
    extra: dict = {}
    if cfg.reasoning_effort:
        extra["reasoning"] = {"effort": cfg.reasoning_effort}
    llm = OpenRouterLLMService(api_key=cfg.openrouter_api_key, settings=OpenRouterLLMService.Settings(
        model=cfg.llm_model, provider=cfg.provider_prefs, max_completion_tokens=cfg.max_output_tokens, extra=extra))

    context = LLMContext()
    user_agg, assistant_agg = LLMContextAggregatorPair(
        context, user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(),
            # The AI disclosure and the first question cannot be talked over (or cut by background noise).
            user_mute_strategies=[MuteUntilFirstBotCompleteUserMuteStrategy()]))
    confidence = ConfidenceTracker()
    directing = InterviewDirector(director, recorder, confidence)
    telemetry = Telemetry(recorder)
    latency = UserBotLatencyObserver()

    pipeline = Pipeline([transport.input(), stt, confidence, user_agg, directing, llm, tts, transport.output(), assistant_agg])
    worker = PipelineWorker(pipeline, params=PipelineParams(enable_metrics=True, enable_usage_metrics=True),
                            observers=[telemetry, latency], idle_timeout_secs=None,
                            processor_unusable_policy=ProcessorUnusablePolicy.END)
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)

    state = {"reason": None, "joined": False, "present": False, "started": time.time(), "joins": 0, "opened": False}
    timers: list[asyncio.Task] = []
    reconnect_timer: asyncio.Task | None = None

    client_ready = asyncio.Event()

    async def _client_ready(_rtvi):
        client_ready.set()
    worker.rtvi.add_event_handler("on_client_ready", _client_ready)

    @latency.event_handler("on_latency_measured")
    async def _on_latency(_obs, value: float):
        telemetry.latencies.append(round(float(value), 3))

    async def end(reason: str):
        if state["reason"]:
            return
        state["reason"] = reason
        directing.accepting = False  # nothing new is decided from here on
        timers.append(asyncio.create_task(cancel_if_stuck()))  # armed first: a failing write can't leave us running
        try:
            await directing.flush_answer()
        except Exception as exc:  # noqa: BLE001 - the call still ends, as a technical ending
            # The candidate's last answer could not be saved: never hand this over as an ordinary submission.
            logger.warning(f"Saving the last answer failed: {type(exc).__name__}")
            telemetry.errors.append({"service": "recorder", "fatal": True})
            state["reason"] = "answer_save_failed"
        try:
            await recorder.event("ending", {"reason": state["reason"]})
        except Exception as exc:  # noqa: BLE001 - an event is telemetry only
            logger.warning(f"Recording the end of the call failed: {type(exc).__name__}")
        await worker.queue_frame(EndFrame())

    async def end_after(seconds: float, close_step):
        await asyncio.sleep(seconds)
        if directing.current_step is close_step and not directing.held:
            director.closed = True
            await end("completed")

    async def cancel_if_stuck():
        await asyncio.sleep(15)  # a graceful end normally takes a second or two
        if not worker.has_finished():
            await runner.cancel()

    system_texts: set[str] = set()

    async def speak_system(text: str, kind: str):
        system_texts.add(text.strip())
        await recorder.segment({"seq": directing.next_seq(), "speaker": "interviewer", "kind": kind, "question_id": None,
                                "text": text, "started_at": time.time(), "ended_at": None, "interrupted": False})
        await worker.queue_frames([TTSSpeakFrame(text)])

    async def deadline_watch():
        """Re-reads cfg.deadline every half second, so an audited extension (synced by the agent service) applies."""
        warned = False
        while not state["reason"]:
            left = cfg.deadline - time.time()
            director.deadline = cfg.deadline
            if warned and left > 90:
                warned = False  # extended after the warning: warn again near the new deadline
            if not warned and 0 < left <= 60 and not director.closing:
                warned = True
                await worker.queue_frames([RTVIServerMessageFrame(data={"type": "time_warning", "seconds_left": int(left)})])
                await speak_system(warning_text(int(left)), "warning")
                await recorder.event("time_warning", {"seconds_left": int(left)})
            if left <= 0:
                # The agent service syncs extensions every few seconds; ask the database before closing for time,
                # and commit to the close there so an extension can't arrive after it.
                confirm = getattr(recorder, "confirm_deadline", None)
                new_deadline = await confirm() if confirm else None
                if new_deadline is None or new_deadline <= time.time():
                    break
                cfg.deadline = new_deadline
                continue
            await asyncio.sleep(0.5)
        if state["reason"]:
            return
        directing.accepting = False  # answers after the deadline are not accepted
        director.timeout()
        await recorder.event("deadline_reached", {})
        await worker.queue_frames([RTVIServerMessageFrame(data={"type": "deadline_reached"})])
        if not director.closed:
            await speak_system(TIMEOUT_TEXT, "timeout")
        await asyncio.sleep(9)  # let the closing line play; the room expires shortly after anyway
        await end("deadline")

    async def stop_watch():
        """An outside stop (candidate ended, ops void, shutdown) ends the call; a stuck pipeline is cancelled."""
        if cfg.stop is None:
            return
        await cfg.stop.wait()
        await end(cfg.stop_reason or "stopped")

    async def hard_stop():
        """Bounded session: never run past the deadline plus a minute, whatever happens inside the pipeline."""
        while time.time() < cfg.deadline + 60:
            await asyncio.sleep(1)
        state["reason"] = state["reason"] or "hard_stop"
        await runner.cancel()

    async def join_watch():
        await asyncio.sleep(cfg.join_grace_seconds)
        if not state["joined"]:
            await end("candidate_never_joined")

    async def reconnect_watch():
        await asyncio.sleep(max(1.0, min(cfg.reconnect_grace_seconds, cfg.deadline - time.time())))
        if not state["present"]:
            await end("candidate_left")

    def is_candidate(participant: dict) -> bool:
        info = participant.get("info") or {}
        return (info.get("userId") or participant.get("user_id")) == cfg.candidate_user_id

    @transport.event_handler("on_participant_joined")
    async def _joined(_t, participant):
        nonlocal reconnect_timer
        if not is_candidate(participant):
            await recorder.event("unexpected_participant", {})
            return
        first = not state["joined"]
        state["joined"] = state["present"] = True
        state["joins"] = join_no = state["joins"] + 1
        if reconnect_timer:
            reconnect_timer.cancel()
            reconnect_timer = None
        await recorder.event("candidate_joined", {"reconnect": not first})
        if first:
            timers.append(asyncio.create_task(deadline_watch()))
        timers.append(asyncio.create_task(speak_when_ready(join_no)))

    async def speak_when_ready(join_no: int):
        """Don't start talking before the candidate's page can play our audio: wait for the client's RTVI
        'client-ready' (our interview page sends it once audio is playing), or a few seconds (other clients),
        then a short pause."""
        client_ready.clear()
        try:
            await asyncio.wait_for(client_ready.wait(), timeout=cfg.ready_timeout_seconds)
        except asyncio.TimeoutError:
            pass
        await asyncio.sleep(1.0)
        if state["reason"] or not state["present"] or state["joins"] != join_no:
            return  # the call ended, they left, or a newer join's task speaks instead
        # The opening (disclosure and first question) until they have heard it, even if they rejoin before it plays.
        directing.pending = director.opening() if not state["opened"] else director.resume()
        await worker.queue_frames([LLMRunFrame()])

    @transport.event_handler("on_participant_left")
    async def _left(_t, participant, reason):
        nonlocal reconnect_timer
        if not is_candidate(participant):
            return
        state["present"] = False
        await recorder.event("candidate_left", {"reason": str(reason)[:40]})
        if reconnect_timer is None and not state["reason"]:
            reconnect_timer = asyncio.create_task(reconnect_watch())

    @assistant_agg.event_handler("on_assistant_turn_stopped")
    async def _assistant_done(_agg, message):
        step = directing.current_step
        text = getattr(message, "content", "") or ""
        interrupted = bool(getattr(message, "interrupted", False))
        if not text.strip() or text.strip() in system_texts:
            return  # warnings and the time-up notice are recorded when they are queued
        directing.delivered(interrupted)
        if step and step.kind == "intro":
            state["opened"] = True
        await recorder.segment({
            "seq": directing.next_seq(), "speaker": "interviewer", "kind": step.kind if step else "other",
            "question_id": step.question.id if step and step.question else None, "text": text,
            "started_at": None, "ended_at": time.time(), "interrupted": bool(getattr(message, "interrupted", False)),
        })
        if step and step.kind == "close" and not state["reason"]:
            if interrupted:
                # They were still finishing their answer: let them, then a short goodbye ends the call. If nothing
                # more comes, end anyway.
                timers.append(asyncio.create_task(end_after(12.0, step)))
                return
            director.closed = True
            await asyncio.sleep(1.5)
            await end("completed")

    @transport.event_handler("on_left")
    async def _bot_left(_t):
        await end("room_closed")

    timers.extend([asyncio.create_task(join_watch()), asyncio.create_task(stop_watch()), asyncio.create_task(hard_stop())])
    try:
        await runner.run()
    finally:
        for t in timers + ([reconnect_timer] if reconnect_timer else []):
            t.cancel()
        if not state["reason"] and any(e.get("fatal") for e in telemetry.errors):
            state["reason"] = "provider_failure"
        if state["reason"] in (None, "pipeline_ended") and telemetry.errors:
            state["reason"] = "provider_failure"
        reason = state["reason"] or "pipeline_ended"
        summary = {
            "duration_seconds": round(time.time() - state["started"], 1),
            "stt": {"provider": "deepgram", "model": cfg.stt_model},
            "tts": {"provider": "deepgram", "voice": cfg.tts_voice},
            "llm": {"provider": "openrouter", "model": cfg.llm_model, "prompt_version": PROMPT_VERSION},
            "questions_asked": director.index + 1, "followups": director.followups_total,
            **telemetry.summary(),
        }
        await recorder.finish(reason, summary)
        logger.info(f"Live interview call ended: {reason}")
    return state["reason"] or "pipeline_ended"
