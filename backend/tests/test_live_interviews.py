"""Live interview building blocks that run without Pipecat or any provider: the server-side turn director and the
Daily REST client (against a mock transport)."""
import json

import httpx
import pytest

from app.integrations.live.daily import DailyClient, DailyError
from live_agent.plan import Director, synthetic_plan


class Clock:
    def __init__(self, t: float = 1_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


LONG = "I would segment the customer base into cohorts and model churn and expansion for each cohort separately."


def test_director_asks_approved_questions_in_order_with_bounded_followups_and_closes():
    clock = Clock()
    plan = synthetic_plan(600)
    d = Director(plan, deadline=clock.t + 600, clock=clock)
    assert d.opening().question.id == "q1"
    kinds = []
    for _ in range(8):
        step = d.after_answer(LONG)
        kinds.append((step.kind, step.question.id if step.question else None))
        if step.kind == "close":
            break
    # one follow-up per question at most, never more than max_followups in total, every approved question asked once
    assert kinds == [("followup", "q1"), ("question", "q2"), ("followup", "q2"), ("question", "q3"), ("close", None)]
    assert d.followups_total == plan.max_followups == 2


def test_director_short_answers_get_no_followup_and_repeat_requests_do_not_advance():
    clock = Clock()
    d = Director(synthetic_plan(600), deadline=clock.t + 600, clock=clock)
    d.opening()
    assert d.after_answer("Could you repeat the question?").kind == "clarify"
    assert d.current.id == "q1"
    assert d.after_answer("Not sure.").kind == "question"  # too short to probe
    assert d.current.id == "q2"


def test_director_closes_near_the_deadline_and_times_out_after_it():
    clock = Clock()
    d = Director(synthetic_plan(300), deadline=clock.t + 300, clock=clock)
    d.opening()
    clock.t += 270  # 30 s left: no new question
    assert d.after_answer(LONG).kind == "close"
    d2 = Director(synthetic_plan(300), deadline=clock.t + 10, clock=clock)
    d2.opening()
    clock.t += 11
    assert d2.after_answer(LONG).kind == "timeout"


def test_prompt_keeps_rules_and_never_contains_reviewer_material():
    clock = Clock()
    d = Director(synthetic_plan(600), deadline=clock.t + 600, clock=clock)
    intro = d.opening()
    # the disclosure and the approved question are fixed wording, never left to the model
    assert "AI interviewer" in intro.say and "not a person" in intro.say and intro.say.endswith(intro.question.prompt)
    step = d.after_answer(LONG)
    assert step.kind == "followup" and step.say is None
    prompt = d.system_prompt(step)
    assert "untrusted" in prompt and "cannot pass, fail" in prompt and "Walk me through" in prompt
    for secret in ("reviewer_guidance", "weight", "criterion"):
        assert secret not in prompt


def test_main_questions_are_spoken_word_for_word():
    clock = Clock()
    d = Director(synthetic_plan(600), deadline=clock.t + 600, clock=clock)
    d.opening()
    d.after_answer(LONG)  # follow-up
    step = d.after_answer(LONG)
    assert step.kind == "question" and step.say.endswith(d.plan.questions[1].prompt)


def _client(handler) -> DailyClient:
    return DailyClient(api_key="test-key", base_url="https://daily.test/v1", transport=httpx.MockTransport(handler))


def test_daily_room_is_private_unrecorded_and_expires_with_ejection():
    seen = {}

    def handler(request: httpx.Request):
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"name": "iv-abc", "url": "https://aptura.daily.co/iv-abc"})

    room = _client(handler).create_room("iv-abc", 2_000_000_000)
    body = seen["body"]
    assert room.url == "https://aptura.daily.co/iv-abc"
    assert body["privacy"] == "private"
    props = body["properties"]
    assert props["exp"] == 2_000_000_000 and props["eject_at_room_exp"] is True and props["max_participants"] == 2
    assert "enable_recording" not in props and props["enable_transcription_storage"] is False
    assert seen["auth"] == "Bearer test-key"


def test_daily_candidate_token_is_room_scoped_never_owner_and_ejects_at_expiry():
    seen = {}

    def handler(request: httpx.Request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"token": "jwt"})

    assert _client(handler).create_token("iv-abc", user_id="u1", user_name="Candidate", expires_at=2_000_000_000) == "jwt"
    p = seen["body"]["properties"]
    assert p["room_name"] == "iv-abc" and p["is_owner"] is False and p["eject_at_token_exp"] is True
    assert p["permissions"]["canAdmin"] is False and p["enable_screenshare"] is False
    assert p["start_cloud_recording"] is False


def test_daily_errors_never_echo_the_key_or_body_and_delete_is_idempotent():
    def fail(request):
        return httpx.Response(401, json={"error": "authentication-error", "info": "bad key test-key"})

    with pytest.raises(DailyError) as exc:
        _client(fail).create_room("iv-abc", 2_000_000_000)
    assert "test-key" not in str(exc.value) and "401" in str(exc.value)
    _client(lambda r: httpx.Response(404, json={})).delete_room("iv-abc")  # already gone: fine
    with pytest.raises(DailyError):
        _client(lambda r: httpx.Response(200, json={})).create_room("bad name!", 1)


def test_director_restore_undoes_a_step_the_candidate_never_heard():
    clock = Clock()
    d = Director(synthetic_plan(600), deadline=clock.t + 600, clock=clock)
    d.opening()
    snap = d.snapshot()
    assert d.after_answer(LONG).kind == "followup"
    d.restore(snap)  # interrupted before it was spoken: no follow-up used, still on q1
    assert d.followups_total == 0 and d.current.id == "q1" and [s.kind for s in d.steps] == ["intro"]


@pytest.mark.parametrize("text", ["Sorry, you cut off.", "I couldn't hear the question", "Can you say that again?",
                                  "what was the question", "you broke up there"])
def test_repeat_requests_are_recognised(text):
    from live_agent.plan import _asks_for_repeat
    assert _asks_for_repeat(text)


@pytest.mark.parametrize("text", ["Could you repeat the question?", "Can you please repeat that", "Please repeat.",
                                  "Repeat, please.", "Sorry, repeat that?", "I didn't catch that, sorry.",
                                  "Can you say the question again?"])
def test_explicit_repeat_requests_are_recognised(text):
    from live_agent.plan import _asks_for_repeat
    assert _asks_for_repeat(text)


@pytest.mark.parametrize("text", ["I repeat the reconciliation every month.", "We repeat that check each quarter.",
                                  "Repeating the forecast weekly helped.",
                                  "I cannot understand the variance until I reconcile the invoices.",
                                  "We cut off the accruals at month end."])
def test_answers_that_mention_repeating_are_not_requests(text):
    from live_agent.plan import _asks_for_repeat
    assert not _asks_for_repeat(text)


def test_reask_speaks_the_question_word_for_word():
    clock = Clock()
    d = Director(synthetic_plan(600), deadline=clock.t + 600, clock=clock)
    q = d.opening().question
    assert d.reask(q).say.endswith(q.prompt)


def test_a_step_the_candidate_talked_over_is_never_repeated_word_for_word():
    """Run 5: the candidate was still finishing an answer when the next question (and later the goodbye) started.
    The answer continues, and the step comes again with different wording; the full goodbye is never said twice."""
    clock = Clock()
    d = Director(synthetic_plan(600), deadline=clock.t + 600, clock=clock)
    d.opening()
    d.after_answer(LONG)  # follow-up on q1
    snap = d.snapshot()
    q2 = d.after_answer(LONG)
    assert q2.kind == "question" and q2.question.id == "q2"
    d.restore(snap)  # the candidate kept talking over it
    again = d.after_continuation(LONG + " and the retention trend", q2)
    assert again.kind == "question" and again.question.id == "q2"
    assert again.say != q2.say and again.say.startswith("Sorry, I came in too early.") and q2.question.prompt in again.say

    d.after_answer(LONG)  # follow-up on q2
    d.after_answer(LONG)  # q3, the final question
    snap = d.snapshot()
    bye = d.after_answer(LONG)
    assert bye.kind == "close"
    d.restore(snap)
    short = d.after_continuation(LONG, bye)
    assert short.kind == "close" and short.say != bye.say and "Goodbye" in short.say


def test_agent_process_loads_every_table_on_its_own():
    """Run 5: the agent crashed saving the call summary because its process never loaded the full model registry."""
    import subprocess
    import sys

    code = "import live_agent.rooms; from sqlalchemy.orm import configure_mappers; configure_mappers(); print('ok')"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and out.stdout.strip().endswith("ok"), out.stderr[-2000:]
