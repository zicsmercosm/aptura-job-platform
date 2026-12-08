# Live AI interviews (experimental)

A real-time spoken interview with an AI interviewer, offered as an optional **format** of an existing library
interview. It reuses everything the asynchronous interview already has: immutable versions, catalogue and invitation
visibility, attempts, server deadlines, extensions and voids, evaluation, human decision and reusable qualifications.
The written timed format remains available to every candidate before the call starts.

Status: **experimental, off by default.** Verified end to end on a developer PC with real providers (see *Live test
report*). Not approved for production use with real candidates.

## How it works

```
Browser (Next.js)                     FastAPI (owns the rules)                  Live agent (separate process/container)
 device check, consent  ── join ──▶  eligibility, attempt, deadline             claims requested rooms (SKIP LOCKED lease)
 Pipecat client + Daily ◀─ token ──  1 private Daily room per attempt   ◀──────  heartbeat (capacity), renew every 3 s
        │                            short-lived room-scoped token               Pipecat pipeline:
        │  WebRTC audio only          transcript segments, finalise, audit        Daily in → Deepgram STT → Director →
        └──────────────▶ Daily room ◀──────────────────────────────────────────  Haiku 5.5 (OpenRouter) → Deepgram TTS → Daily out
```

- **FastAPI** decides who may join, creates the room (`privacy: private`, two participants, no recording, expiry =
  deadline + 20 s with ejection) and issues a meeting token for that candidate only (`is_owner: false`,
  `canAdmin: false`, no screenshare or recording). Rejoining issues a fresh token and never moves the deadline. Only
  the API holds the Daily key; Deepgram and OpenRouter keys live only in the agent. The browser never sees a provider key.
- **The agent** (`backend/live_agent/`, image `backend/Dockerfile.live`, compose profile `live`) runs Pipecat 1.18.
  A server-side **Director** chooses every step: the disclosure and every approved question are fixed templates spoken
  word for word; only an optional follow-up is written by the model, inside the version's competencies. The model
  cannot end the interview, award anything or change time. Each turn sends a system prompt plus the last 6 messages,
  not the whole transcript.
- **Time**: the agent re-reads the server deadline every 0.5 s (ops extensions apply live), warns at one minute
  (spoken and on screen), starts closing at min(45 s, 15 % of the duration) left, stops accepting speech at the
  deadline, and leaves. The API finalises at the deadline even if the agent is gone, and a sweeper closes rooms whose
  agent lease lapsed.
- **Transcript**: saved progressively, segment by segment, with speaker, question, timing, STT confidence and an
  *uncertain* flag. At the end it becomes the answers for the existing evaluation service (speaker-attributed, with
  candidate-only evidence quotes) and the attempt goes to a person.
- **Technical failures** (`provider_failure`, `agent_lost`, `agent_error`, `room_error`, `agent_shutdown`,
  `hard_stop`) are flagged for ops and never count as a fail; ops can void the attempt with a reason.

## Candidate experience

- **Setup check** before joining: microphone permission and a live level meter ("We can hear you"), a microphone
  picker, an optional speaker test tone generated in the browser, and an optional camera preview. Microphone and
  camera are requested separately, so refusing or lacking a camera never blocks the microphone. Start needs the
  microphone and some sound heard; "Skip the sound check" covers a quiet room. Unsupported browsers are told so and
  pointed at the written format. The chosen microphone is the call's audio source from the start (Daily
  `audioSource`), so audio never goes out from the default input first. The candidate's tile names the microphone the
  call reports in use; if it differs from the chosen one, a warning offers to switch back (on the Daily call object
  itself, so a failed or partial switch is reported, never left as an unhandled rejection). If Daily can't join
  with the chosen microphone (unplugged, in use), the call joins with the default input instead and says so, and
  later reconnects keep the default (each one says so) until the candidate switches back successfully; that choice is
  then pinned again on reconnects. The tile's device report is cleared on every reconnect, so it and the mismatch
  warning only show what the new connection reports. Leaving or ending the call cancels any connection attempt in
  progress: a join request still waiting for the server, a pending join, and a default-input retry that is still
  closing the failed client. None of them can start a connection afterwards. If the failed client's disconnect itself
  fails, no replacement is started (it might still hold the microphone); the candidate is told to reload to rejoin, and
  the deadline is unchanged. A missing device can't lock the candidate out of a running attempt. The browser can't prove
  which physical device is used beyond what it reports.
- **Call layout**: an AI interviewer panel (a neutral mark with audio-driven bars and a Speaking / Considering your
  answer / Listening state; never a face or avatar) next to the candidate's own tile (local camera or a placeholder,
  with a mic level and a muted marker). A control bar has Mute, Camera, Captions and End. A header shows the question
  stepper, the server-anchored countdown with a time-used bar (red in the last minute) and the connection state.
- **Captions**: the saved transcript, plus the interviewer's and the candidate's latest words straight from the call
  (marked as not yet saved) until the saved transcript has them. Captions can be hidden.
- **Camera**: off by default, optional, and only a local preview. The self-view is a separate browser stream that
  is never given to the call client (`enableCam: false`); the agent has video input disabled. No frame is sent,
  analysed or recorded.

## Reviewer analysis (evaluation `interview-eval-v2`)

The existing evaluation service (written and live interviews) now also returns, for the reviewer only:

- `per_question`: for the answered questions the model returns (it may leave some out; questions with no answer are
  listed separately in `unscored_questions` and never analysed): answered or not, key points made, verbatim evidence from that question's candidate words, and what
  the question asked for that the answer did not show.
- `strengths` (each needs a verified quote) and `knowledge_gaps` (`not_demonstrated`, which needs no quote because it
  describes an absence, or `incorrect`, which must quote the wrong statement).
- `follow_up_questions` tied to a question and to what they probe; one without a scored question is dropped and
  counted (v1 plain-text follow-ups still render).

Checks on the model output: a quote counts only if it is verbatim in the candidate's own words for that question
(interviewer lines never count); unsupported points and entries for unknown questions are dropped and counted; text
about the person rather than the answer (accent, voice, fluency, filler words, emotion, nervousness, personality,
appearance, eye contact, facial expression, body language, confidence as a trait) is removed and counted. The same
four dimensions are scored as before, separately, with no composite. Technical terms that contain those words (voice
activity detection, passive voice, emotion recognition, accented characters, confidence intervals) are kept. The
word list backs up the prompt; it can't catch every paraphrase, so the reviewer still reads the advice against the
transcript. Over-long or extra advisory items are cut to size, and a malformed advisory entry (an unknown gap kind, a missing
field) is dropped and counted, rather than failing the whole evaluation, and the
per-question list has room for every main and follow-up question. If the whole analysis still doesn't fit in one
response, the evaluation is asked again for scores only and says so, so an oversized analysis never costs the scores.
A dimension quote (which has no question) links only when exactly one scored answer contains it, and a quote
highlights a transcript line only when it is the one line in that question with those words (otherwise the jump goes
to the question). These checks prove the quote is the candidate's own words; they do not prove it supports the note
beside it, and the ops page says so next to the advice. The candidate never receives any of it; a person decides.

The ops page shows a transcript-quality card (how the call ended, joins, unclear segments, response time; never
scored), the conversation under each question with the AI's notes, dimension cards with their definitions and a
clear "No basis to score", strengths / gaps / follow-ups whose quotes jump to the transcript line, and the AI's
suggested score next to the reviewer's own score input.

## Configuration

| Variable | Where | Default | Notes |
|---|---|---|---|
| `LIVE_INTERVIEW_ENABLED` | API, agent | `false` | Off in the repo and in hosted test environments. |
| `LIVE_INTERVIEW_TRANSPORT` | API | `daily` | `fixture` = scripted, labelled transcript with no call and no providers (automated and hosted tests). |
| `DAILY_API_KEY` | API, agent | — | Daily REST key (64 hex characters). Not the Pipecat Cloud `pk_` key. |
| `DEEPGRAM_API_KEY` | agent only | — | STT and TTS. |
| `OPENROUTER_API_KEY` | agent | — | Existing OpenRouter config; routing restrictions and usage reporting apply. |
| `LLM_PROVIDER` | agent (Compose also gives it to the API and worker) | — | Must be `openrouter`; otherwise the agent reports itself unavailable. In Compose it switches the whole stack's LLM calls to OpenRouter (see below). |
| `LIVE_INTERVIEW_MODEL` | agent | Haiku 5.5 | Per-capability model setting (`live_interview`). No silent fallback. |
| `LIVE_INTERVIEW_STT_MODEL` / `_STT_LANGUAGE` / `_TTS_VOICE` | agent | `nova-3-general` / `en` / `aura-2-helena-en` | |
| `LIVE_INTERVIEW_MAX_CONCURRENT` | agent | 2 | Calls per agent; the API refuses new calls when no agent has a free slot. |
| `LIVE_INTERVIEW_MAX_MINUTES` | API | 45 | Longest publishable live duration. |

Missing keys disable the feature (the page explains it and offers the written format); startup never fails.

Run locally with real providers (keys in your local `.env`, never committed). Compose gives `LLM_PROVIDER` to the API
and worker as well as the agent, so with `LLM_PROVIDER=openrouter` in `.env` CV extraction, grading and every other
LLM call of that stack also go to OpenRouter. Do this only on an isolated trial stack with synthetic data, not on a
stack that may receive real CVs:

```bash
LIVE_INTERVIEW_ENABLED=true docker compose --profile live up -d --build
```

Smoke test without the app (runs in the agent image, which has the live dependencies and reads the keys from `.env`;
it prints a Daily link to join):

```bash
LIVE_INTERVIEW_ENABLED=true docker compose --profile live run --rm live-agent \
  python -m live_agent.poc --minutes 5 --join-wait 900
```

Ending a call: when the candidate presses End, the API records the request and the agent saves the answer in progress
and finalises within a few seconds. If the agent doesn't confirm within 20 s, the room is closed and the attempt is
finalised as `end_unconfirmed`, a technical ending ops can review or void, because the answer in progress may be
missing. That fallback runs in the agent's sweeper and also in the API whenever the candidate's page polls (or the
session is read after its deadline: a candidate End the agent still hasn't confirmed by then is `end_unconfirmed`
whatever its age, so an End pressed just before time-up can't pass as an ordinary deadline ending). If the candidate closes the page and no agent is running, the attempt stays
pending until one of those runs. An answer the agent could not save ends the call as `answer_save_failed`
(also technical). Candidate speech counts by when it was spoken: a turn that ended before the deadline is saved even
if transcription finishes after it, or the candidate has started speaking again by the time it arrives, as long
as the call's room has not ended yet. A transcript that arrives after
the attempt was finalised is not saved and does not reach the evaluated answer. When time runs out, the
agent re-reads the deadline from the database and commits to the close there, so an ops extension can't arrive after
the time-up line. A Daily room whose deletion failed is retried by the sweeper.

### Rollback

1. Stop offering it: set `LIVE_INTERVIEW_ENABLED=false` for the API and restart the API. New calls are refused and
   the page offers only the written format; a candidate whose call is already running can still rejoin it (keep
   `DAILY_API_KEY` set until the drain ends).
2. Drain: wait for running calls to end (they stop at their deadline, at most `LIVE_INTERVIEW_MAX_MINUTES` plus a
   minute), or stop the agent (`docker compose --profile live stop live-agent`): running calls end as technical
   endings, which ops can void so they never count as attempts.
3. Back up the database before any schema rollback. Migration 0012 only adds room bookkeeping columns; 0011's downgrade refuses to run while live data exists
   unless `APTURA_ALLOW_DESTRUCTIVE_DOWNGRADE=1` is set, because it drops transcripts and rooms.
4. If you downgraded migration 0012, run `alembic upgrade head` first (the API also migrates on start). Then opt in again with `LIVE_INTERVIEW_ENABLED=true` and start the agent.

## Data, processors and retention

| Processor | Receives | Purpose |
|---|---|---|
| Daily (WebRTC) | Candidate audio stream (not stored: recording disabled), participant display name | Real-time call |
| Deepgram | Candidate audio for transcription; interviewer text for speech | STT and TTS. `mip_opt_out=true` (no use for model improvement). |
| OpenRouter → Anthropic (Haiku 5.5) | System prompt, interview questions, last 6 transcript messages | Running the conversation |
| OpenRouter → model for evaluation | Speaker-attributed transcript | The existing evaluation service (assists a human) |

- **Not collected**: audio or video recordings, camera frames (the camera preview is local to the browser and never
  joins the call), emotion, voice or appearance analysis.
- **Stored** in Postgres: transcript segments, timing, end reason, joins, telemetry (model, providers, token counts,
  latency, errors). Retention follows the interview record. A retention period and deletion job for transcripts must be
  agreed before production.
- **Access**: the candidate sees their own transcript; ops reviewers see transcript and telemetry. Every join,
  rejoin, end, extension and void is audited.

Before production: data-processing agreements and regions with Daily, Deepgram and OpenRouter/Anthropic; a DPIA
covering automated interviewing; a retention period; legal review of the disclosure; accessibility review; a load and
cost test. This build does **not** claim full compliance with any regulation.

## Live test report (developer PC, 2026-12-07)

Synthetic FP&A interview (three questions), 5-minute limit, one candidate on a laptop microphone.

| Run | Result | Fixed after |
|---|---|---|
| 1 | Worked end to end. Pauses split one answer into several, so the questions ran out early. | Fragments joined into one answer. |
| 2 | "Works nicely." An interruption at the start of Q2 let the model write its own question. | Every step except follow-ups is a fixed template. |
| 3 | Short pauses moved on too early; closed 40 s early; goodbye said twice. | Hold before deciding; close threshold min(45 s, 15 %); one close. |
| 4 | Warning exactly at T-60; no speech saved after the deadline; agent left 12 s after it. Opening not heard (audio started before the browser could play it). | Agent waits for the browser's ready signal + 1 s; the first sentence can't be interrupted; an interrupted question is re-asked. |
| 5 (in the app) | "The experience was great"; the opening was heard. A no-turn fallback fired while the candidate was still talking, so Q2 and the goodbye were said twice and answers were cut; the agent failed to save telemetry. | Fallback armed only after the candidate stops speaking, nothing decided while they speak, an interrupted close waits for them; telemetry save fixed. These fixes and the later review fixes still need a live re-run. |

Latency (run 1, p50): Haiku first token 0.36–0.53 s, Deepgram TTS first audio ~0.20 s, STT ~0.38 s; end of candidate
speech to interviewer speech ~1.3–2.3 s (most of it is the deliberate hold that stops the interviewer cutting in).

Automated: backend unit and API tests (`test_live_interviews.py`, `test_live_interview_api.py`, `test_interview_analysis.py`); the interviewer's
turn-taking with scripted turns (`test_live_pipeline.py`: repeat requests, late transcripts, the deadline, failed
saves), which needs the agent's dependencies and is skipped without them
(`pip install -r requirements-live.txt -r requirements-dev.txt && pytest tests/test_live_pipeline.py`); and Playwright tests
with the fixture transport (`apps/web/e2e/live-interview.spec.ts`): consent gate, ending early, countdown, refresh and rejoin,
captions, finalisation and the ops transcript, plus the setup check (camera off by default, a refused camera never
blocking the microphone), the call layout and controls, and the reviewer's analysis view.
The fixture call has no media, so the microphone logic (`apps/web/lib/live-mic.ts`) is tested separately against a
controlled stand-in for the Daily call object (`apps/web/e2e/live-mic.spec.ts`, no browser needed): a failed switch is
reported once and never becomes an unhandled rejection, a slow switch isn't reported early, a different device reported by
Daily is shown and flagged, a stale outcome is ignored, no global rejection handler is installed, and a chosen microphone
that can't join falls back to the default once, a join cancelled by leaving the page never retries, leaving while the failed client closes stops the retry, and a successful switch back pins the choice for later reconnects. Still for a spoken run with two microphones: the same paths on real Daily.

## Real-provider test (developer PC, 2026-12-08, PR 7)

Synthetic FP&A interview taken by the developer (not an FP&A specialist, so short answers: a pipeline check, not a
quality judgement). Stack: Daily, Deepgram nova-3 STT and aura-2 TTS, Claude Haiku 5.5 via OpenRouter, on the first
PR 7 commit (ef180b9).

- Call: 95 s, one join, ended by the candidate during Q2. The interviewer asked one clarifying follow-up on an
  unclear Q1 answer, then moved on. Five transcript segments, none flagged unclear.
- Latency: interviewer response p50 ~3.2 s (2 responses); model first token 1.28 s, STT 0.35 s p50, TTS 0.14 s p50.
  1,152 model tokens for the call.
- Candidate view: setup check, AI interviewer panel, local-only camera preview ("Only you see this"), captions,
  question stepper, timer and connection state all worked.
- Ops page: the transcript-quality card, live transcript and per-question exchanges rendered; Q3 showed "Not reached".
- Evaluation: **failed** with a 502 on that commit. Haiku returned four "not covered" points for Q1 where the schema
  allowed three, and the whole result was rejected (2,863 prompt / 2,415 output tokens, ~$0.0015). The same model
  output, replayed against the round 1 fix (over-long advisory lists are cut, not rejected), passes with the list
  trimmed to three. The evaluation was not re-run live on the fixed code; regression test:
  `test_round1_over_long_advice_is_cut_not_rejected_and_covers_follow_up_questions`.
- Found and fixed afterwards: a question that was asked but not answered had no label (now "Asked, but not answered
  in the live interview"), and the model name was shown with a capital first letter.

## Limitations

- Provider reconciliation (accepted trade-offs for the experiment): Daily creates a room before Aptura commits its
  record, so if the token or the database commit then fails, a private room can be left without an Aptura owner. No
  token was issued for it and it expires at the session deadline plus 20 s. An extension Daily rejects is refused;
  if Daily accepted it but the reply was lost, the Daily room may stay open longer than Aptura's deadline, but the
  agent closes the call at Aptura's deadline and deletes the room only while it is running. If the agent has
  stopped, the room closes at its extended Daily expiry, or earlier when a later API read closes it. A provisioning record written before the
  provider call would close both gaps before production. The reverse case has the same cause: ending or voiding a
  call deletes the Daily room before Aptura commits, so if that commit fails the attempt still shows as open and a
  rejoin points at a room Daily has already removed. The candidate sees the call fail to connect, and the attempt is
  finalised at its deadline or by the next End. Recording the close intent first would fix this too.
- Evaluation lock: the evaluation holds the interview row lock through its provider call, as before; when the
  detailed analysis is truncated, the scores-only retry runs under the same lock, so a manual decision on that
  interview can wait for one extra provider call (bounded by the client timeout). A manual decision takes the
  expert's decision lock before waiting for that row, so other work that needs that lock can wait too: other decisions
  for the same expert, an expert starting a separate assessment, or a new qualification requirement for them, even
  though none of these asks for an evaluation (and also when the retry fails). Provider timeouts bound each request, not
  the total lock wait. Voiding a technical attempt takes the same interview row lock, so it also waits for the retry
  before it can record the cancellation and notify the candidate. Accepted for now: splitting the
  evaluation into a lock-free provider call and a short locked save would remove it.
- Admission: new joins take one database lock that is held through Daily room creation, token issue and the
  commit, so slots can't be oversubscribed. A slow Daily call (at most 15 s, the client timeout) delays other
  candidates' joins in that window, never running calls or rejoins to an existing room. That is acceptable for an
  experiment with a handful of slots; the same provisioning record (reserve a slot, commit, then call Daily) would
  remove it before production.

- English only; one interviewer voice; no recordings, avatars or audio analytics (deliberately out of scope).
- Turn-taking is tuned for a quiet room; heavy background noise or speaker echo without headphones can cut answers.
- A long silent pause (over ~2 s) may still be taken as the end of a short answer; the candidate can keep talking and
  it is joined to the same answer unless the next question has started.
- One agent process handles `LIVE_INTERVIEW_MAX_CONCURRENT` calls; scaling beyond a few concurrent calls is untested.
- Provider outages end the call as a technical failure (no automatic switch to another provider, by design).

## Demo suitability

Suitable for a supervised demo with synthetic data, on a machine that can reach Daily, Deepgram and OpenRouter, using
headphones. Not suitable for real candidates until the production approvals above are done.
