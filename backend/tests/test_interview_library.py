"""PR #5: versioned interview library, reusable interview qualifications, job/project interview requirements,
timed interviews and adaptive follow-ups."""
from datetime import timedelta

from app.core import clock
from app.integrations.ai.base import StructuredResult
from app.modules.interviews.library import FollowUp
from tests.conftest import accept_invitation, make_expert
from tests.test_journey import profile_body
from tests.test_workforce import ready_expert

API = "/api/v1"
QUESTIONS = [
    {"id": "q1", "prompt": "Design a retry policy for a payment webhook consumer.", "type": "technical",
     "competency": "Reliability", "reviewer_guidance": "Look for backoff and dead-letter queues"},
    {"id": "q2", "prompt": "Describe a production incident you led and what changed afterwards.", "type": "behavioural",
     "competency": "Ownership", "required": False},
]


def interview_body(name="Backend reliability", visibility="catalogue", reviewer_guidance="", **version):
    return {"name": name, "description": "Reliability engineering interview", "domain": "Software engineering",
            "competencies": ["Reliability", "Ownership"], "visibility": visibility,
            "version": {"instructions": "Answer in your own words. About 20 minutes.", "questions": QUESTIONS,
                        "rubric": [{"criterion": "Sound retry design", "competency": "Reliability", "description": "Hidden rubric text", "weight": 2}],
                        "reviewer_guidance": reviewer_guidance, "example_questions": ["How would you make a consumer idempotent?"],
                        "answer_formats": ["text"], "max_attempts": 2, "validity_days": 180, **version}}


def publish_interview(ops, **kw):
    d = ops.ok("POST", f"{API}/ops/interview-library", 201, json=interview_body(**kw))
    v = d["versions"][0]
    return ops.ok("POST", f"{API}/ops/interview-versions/{v['id']}/publish")


def pass_interview(ops, e, version_id):
    s = e.ok("POST", f"{API}/me/interview-catalogue/{version_id}/start", 201)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/start")
    e.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/q1", json={"text": "Exponential backoff with jitter and a DLQ."})
    e.ok("POST", f"{API}/me/interviews/{s['id']}/submit")
    ops.ok("POST", f"{API}/ops/interviews/{s['id']}/decide", json={"outcome": "passed", "reason": "Clear, correct design."})
    return s


def job_with(ops, interview_ids, title="Reliability engineer"):
    job = ops.ok("POST", f"{API}/ops/jobs", 201, json={"job_type": "evergreen", "title": title, "interview_version_ids": interview_ids})
    ops.ok("POST", f"{API}/ops/jobs/{job['id']}/publish")
    return job


def test_versions_are_immutable_and_new_versions_do_not_change_sessions(ops, expert):
    v1 = publish_interview(ops)
    assert ops.put(f"{API}/ops/interview-versions/{v1['id']}", json=interview_body()["version"]).status_code == 409
    expert.ok("PUT", f"{API}/me/profile", json=profile_body())
    s = expert.ok("POST", f"{API}/me/interview-catalogue/{v1['id']}/start", 201)
    # Candidates never see reviewer guidance, rubric or example questions.
    blob = str(s)
    assert "Look for backoff" not in blob and "Hidden rubric" not in blob and "idempotent" not in blob
    draft = ops.ok("POST", f"{API}/ops/interview-library/{v1['definition_id']}/drafts", 201)
    assert draft["version"] == 2 and draft["status"] == "draft"
    body = interview_body()["version"] | {"questions": [{"id": "q1", "prompt": "A completely different question about queues."}]}
    ops.ok("PUT", f"{API}/ops/interview-versions/{draft['id']}", json=body)
    r = ops.post(f"{API}/ops/interview-versions/{draft['id']}/publish")
    assert r.status_code == 422 and "what changed" in r.json()["error"]["message"]
    ops.ok("POST", f"{API}/ops/interview-versions/{draft['id']}/publish", json={"change_note": "New question set"})
    again = expert.ok("GET", f"{API}/me/interviews/{s['id']}")
    assert again["version"] == 1 and again["questions"][0]["prompt"].startswith("Design a retry policy")


def test_catalogue_visibility_eligibility_and_concurrent_starts(ops):
    cat = publish_interview(ops, name="Open catalogue interview")
    hidden = publish_interview(ops, name="Invitation only", visibility="invitation")
    e, _ = ready_expert(ops, "cat@test.dev", "Cat Alog")
    names = {i["name"] for i in e.ok("GET", f"{API}/me/interview-catalogue")["items"]}
    assert "Open catalogue interview" in names and "Invitation only" not in names
    assert e.post(f"{API}/me/interview-catalogue/{hidden['id']}/start").status_code == 409
    # Two starts (double click, two tabs) resume one session: no second attempt is spent.
    a = e.ok("POST", f"{API}/me/interview-catalogue/{cat['id']}/start", 201)
    b = e.ok("POST", f"{API}/me/interview-catalogue/{cat['id']}/start", 201)
    assert a["id"] == b["id"]
    item = next(i for i in e.ok("GET", f"{API}/me/interview-catalogue")["items"] if i["version_id"] == cat["id"])
    assert item["attempts_used"] == 1 and item["open_session_id"] == a["id"]
    # An invitation-only interview required by a job the expert can see is listed with that job.
    job_with(ops, [hidden["id"]], "Job needing the invitation-only interview")
    item = next(i for i in e.ok("GET", f"{API}/me/interview-catalogue")["items"] if i["version_id"] == hidden["id"])
    assert item["required_by"][0]["name"] == "Job needing the invitation-only interview" and item["can_start"] is False


def test_qualification_reuse_version_change_and_audited_transition(ops):
    v1 = publish_interview(ops)
    e, _ = ready_expert(ops, "reuse@test.dev", "Re Use")
    pass_interview(ops, e, v1["id"])
    job = job_with(ops, [v1["id"]])
    app_ = e.ok("POST", f"{API}/jobs/{job['id']}/apply", 201, json={})
    assert app_["status"] == "under_review" and app_["interview_steps"][0]["carried_over"] is True

    draft = ops.ok("POST", f"{API}/ops/interview-library/{v1['definition_id']}/drafts", 201)
    v2 = ops.ok("POST", f"{API}/ops/interview-versions/{draft['id']}/publish", json={"change_note": "Harder scenario"})
    # Publishing alone changes nothing for the job or the existing application.
    assert e.ok("GET", f"{API}/me/applications/{app_['id']}")["status"] == "under_review"
    out = ops.ok("POST", f"{API}/ops/interview-versions/{v2['id']}/transition", json={
        "job_ids": [job["id"]], "apply_to_open": True, "reason": "Client requires the updated scenario from today"})
    assert out["requirements_added"] == 1
    got = e.ok("GET", f"{API}/me/applications/{app_['id']}")
    assert got["status"] == "assessing"  # back to steps, never rejected
    assert [s["version"] for s in got["interview_steps"]] == [1, 2] and got["interview_steps"][1]["passed_older_version"] is True
    assert ops.ok("GET", f"{API}/ops/jobs/{job['id']}")["interview_steps"][0]["version"] == 2
    # Repeating the transition is harmless: nothing is added twice.
    again = ops.ok("POST", f"{API}/ops/interview-versions/{v2['id']}/transition", json={
        "job_ids": [job["id"]], "apply_to_open": True, "reason": "Re-running the same transition by mistake"})
    assert again["requirements_added"] == 0 and len(ops.ok("GET", f"{API}/ops/jobs/{job['id']}")["interview_steps"]) == 1
    # Acceptance is enforced on the backend.
    r = ops.post(f"{API}/ops/applications/{app_['id']}/decision", json={"decision": "accept"})
    assert r.status_code == 409 and any(b["code"] == "interview_required" for b in r.json()["error"]["blocked_by"])
    # The v1 pass is kept in history and still counts where v1 is required.
    done = e.ok("GET", f"{API}/me/interview-catalogue")["completed"]
    assert done[0]["version"] == 1 and done[0]["outcome"] == "passed"
    pass_interview(ops, e, v2["id"])
    assert e.ok("GET", f"{API}/me/applications/{app_['id']}")["status"] == "under_review"
    ops.ok("POST", f"{API}/ops/applications/{app_['id']}/decision", json={"decision": "accept"})


def test_multiple_required_interviews_block_assignment_until_passed(ops):
    a = publish_interview(ops, name="Interview A")
    b = publish_interview(ops, name="Interview B")
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Two interviews", "capacity": 3,
                                                         "interview_version_ids": [a["id"], b["id"]]})
    assert [i["name"] for i in p["interviews"]] == ["Interview A", "Interview B"]
    e, eid = ready_expert(ops, "multi@test.dev", "Multi Step")
    pass_interview(ops, e, a["id"])
    m = ops.ok("POST", f"{API}/ops/projects/{p['id']}/invitations", 201, json={"expert_id": eid, "rate": 50})
    accept_invitation(e, m["id"])
    r = ops.post(f"{API}/ops/memberships/{m['id']}/assign")
    assert r.status_code == 409 and [x["message"] for x in r.json()["error"]["blocked_by"] if x["code"] == "interview_required"] == [
        "The assignment needs a passed interview: 'Interview B (v1)'"]
    # An invitation-only requirement can be started from the requirement (B is catalogue anyway).
    pass_interview(ops, e, b["id"])
    ops.ok("POST", f"{API}/ops/memberships/{m['id']}/assign")


def test_timed_interview_server_deadline_reconnect_adjustment_and_void(ops):
    v = publish_interview(ops, duration_minutes=20)
    e, _ = ready_expert(ops, "timed@test.dev", "Tim Ed")
    t0 = clock.now()
    try:
        clock.set_now(t0)
        s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
        assert s["deadline_at"] is None and s["duration_minutes"] == 20  # the timer starts only when the expert starts
        # The questions are released by Start, together with the clock: not in the list or detail before it.
        assert s["questions"] == [] and s["question_count"] >= 1
        assert all(x["questions"] == [] for x in e.ok("GET", f"{API}/me/interviews") if x["id"] == s["id"])
        assert e.ok("GET", f"{API}/me/interviews/{s['id']}")["questions"] == []
        assert ops.ok("GET", f"{API}/ops/interviews/{s['id']}")["questions"]  # ops still see them
        s = e.ok("POST", f"{API}/me/interviews/{s['id']}/start")
        assert s["questions"]
        deadline = s["deadline_at"]
        clock.set_now(t0 + timedelta(minutes=10))
        e.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/q1", json={"text": "Backoff with jitter."})
        again = e.ok("POST", f"{API}/me/interviews/{s['id']}/start")  # reconnect / refresh
        assert again["deadline_at"] == deadline
        clock.set_now(t0 + timedelta(minutes=21))
        r = e.put(f"{API}/me/interviews/{s['id']}/answers/q2", json={"text": "too late"})
        assert r.status_code == 409 and r.json()["error"]["code"] == "interview_time_up"
        got = e.ok("GET", f"{API}/me/interviews/{s['id']}")
        assert got["status"] == "submitted" and got["timing"]["finalised_by"] == "deadline" and got["timing"]["unanswered"] == ["q2"]
        assert got["answers"]["q1"]["text"] == "Backoff with jitter."
        # Technical failure: ops void it (not a fail, not an attempt) and the expert can start again.
        ops.ok("POST", f"{API}/ops/interviews/{s['id']}/void", json={"reason": "Upload service outage during the interview"})
        s2 = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
        assert s2["id"] != s["id"] and s2["attempt_no"] == 2
        item = next(i for i in e.ok("GET", f"{API}/me/interview-catalogue")["items"] if i["version_id"] == v["id"])
        assert item["attempts_used"] == 1
        # Accessibility adjustment, audited, before starting: applied when the timer starts.
        ops.ok("POST", f"{API}/ops/interviews/{s2['id']}/adjust", json={"extra_minutes": 10, "reason": "Approved accessibility adjustment"})
        s2 = e.ok("POST", f"{API}/me/interviews/{s2['id']}/start")
        assert s2["deadline_at"] > s2["started_at"]
        clock.set_now(t0 + timedelta(minutes=21 + 25))
        assert e.ok("PUT", f"{API}/me/interviews/{s2['id']}/answers/q1", json={"text": "still within 30 min"})["status"] == "in_progress"
        # Past the deadline and grace period, an extension is refused whether or not a read has finalised it yet.
        clock.set_now(t0 + timedelta(minutes=21 + 40))
        r = ops.post(f"{API}/ops/interviews/{s2['id']}/adjust", json={"extra_minutes": 10, "reason": "Late request for more time"})
        assert r.status_code == 409 and r.json()["error"]["code"] == "interview_closed"
    finally:
        clock.set_now(None)


def test_adaptive_followups_are_constrained_and_persisted(ops, monkeypatch):
    v = publish_interview(ops, adaptive=True, max_followups=2)
    e, _ = ready_expert(ops, "adapt@test.dev", "Ada Ptive")
    s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    e.ok("POST", f"{API}/me/interviews/{s['id']}/start")
    assert e.post(f"{API}/me/interviews/{s['id']}/followup").status_code == 409  # answer first
    e.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/q1", json={"text": "Exponential backoff, capped, with jitter."})
    # Fixture mode: the next approved example question.
    got = e.ok("POST", f"{API}/me/interviews/{s['id']}/followup")
    assert got["questions"][-1]["prompt"] == "How would you make a consumer idempotent?" and got["questions"][-1]["followup"]
    e.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/followup_1", json={"text": "Store processed ids."})

    class Fake:
        name = "openrouter"

        def structured(self, capability, system, user, tool, schema):
            assert capability == "interview_followup" and "Hidden rubric" not in user
            return StructuredResult(output=FollowUp(competency="Reliability", question="How old were you when you started "
                                                    "programming, and how do you feel about on-call?"),
                                    source="ai", model_id="anthropic/claude-haiku-5.5", usage={})

    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: Fake())
    # A suggestion touching protected characteristics or emotions is rejected; no approved example is left, so none.
    assert e.post(f"{API}/me/interviews/{s['id']}/followup").status_code == 409
    ops_view = ops.ok("GET", f"{API}/ops/interviews/{s['id']}")
    assert [q["id"] for q in ops_view["questions"]] == ["q1", "q2", "followup_1"]


def test_ops_invite_names_the_exact_version_and_respects_attempts(ops):
    v = publish_interview(ops, visibility="invitation", invitation_expiry_days=3)
    e, eid = ready_expert(ops, "inv@test.dev", "In Vite")
    s = ops.ok("POST", f"{API}/ops/interviews", 201, json={"version_id": v["id"], "expert_id": eid})
    assert s["version"] == 1 and s["name"] == "Backend reliability"
    assert ops.post(f"{API}/ops/interviews", json={"version_id": v["id"], "expert_id": eid}).status_code == 409
    notes = e.ok("GET", f"{API}/me/notifications")
    items = notes["items"] if isinstance(notes, dict) else notes
    assert any("Backend reliability (version 1)" in n["title"] for n in items)
    other = make_expert("x@test.dev", "Other Person")
    assert other.get(f"{API}/me/interviews/{s['id']}").status_code == 404


def test_project_transition_blocks_assignment_until_new_version_passed(ops):
    """A project can require only one version of an interview; moving it to a new version is a transition, which adds
    the new version to pending memberships and blocks assignment until it is passed (the v1 pass stays in history)."""
    v1 = publish_interview(ops, name="Project interview")
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Versioned project", "capacity": 2,
                                                         "interview_version_ids": [v1["id"]]})
    e, eid = ready_expert(ops, "projtransition@test.dev", "Proj Transition")
    pass_interview(ops, e, v1["id"])
    m = ops.ok("POST", f"{API}/ops/projects/{p['id']}/invitations", 201, json={"expert_id": eid, "rate": 50})
    accept_invitation(e, m["id"])

    draft = ops.ok("POST", f"{API}/ops/interview-library/{v1['definition_id']}/drafts", 201)
    v2 = ops.ok("POST", f"{API}/ops/interview-versions/{draft['id']}/publish", json={"change_note": "Updated scenario"})
    r = ops.post(f"{API}/ops/projects", json={"name": "Both versions", "capacity": 2,
                                              "interview_version_ids": [v1["id"], v2["id"]]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "duplicate_interview"

    out = ops.ok("POST", f"{API}/ops/interview-versions/{v2['id']}/transition", json={
        "project_ids": [p["id"]], "apply_to_open": True, "reason": "Client requires the updated scenario from today"})
    assert out["requirements_added"] == 1
    r = ops.post(f"{API}/ops/memberships/{m['id']}/assign")
    blocked = [x for x in r.json()["error"]["blocked_by"] if x["code"] == "interview_required"]
    assert r.status_code == 409 and len(blocked) == 1 and "(v2)" in blocked[0]["message"]
    pass_interview(ops, e, v2["id"])
    ops.ok("POST", f"{API}/ops/memberships/{m['id']}/assign")
    versions = {(c["version"], c["outcome"]) for c in e.ok("GET", f"{API}/me/interview-catalogue")["completed"]}
    assert {(1, "passed"), (2, "passed")} <= versions
