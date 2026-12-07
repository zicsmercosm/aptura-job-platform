"""PR #5 review round 2: interview answer revisions, write-request matching, requirement validation, search and
integrity facets."""
from app.modules.compliance.policy import is_write_request
from tests.test_interview_library import publish_interview

API = "/api/v1"


def test_an_older_save_arriving_late_does_not_overwrite_a_newer_answer(ops, expert):
    v = publish_interview(ops)
    s = expert.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    expert.ok("POST", f"{API}/me/interviews/{s['id']}/start")
    url = f"{API}/me/interviews/{s['id']}/answers/q1"
    expert.ok("PUT", url, json={"text": "Newer answer", "revision": 20})
    r = expert.put(url, json={"text": "Older answer", "revision": 10})  # delayed request lands last
    assert r.status_code == 409 and r.json()["error"]["code"] == "stale_revision"
    assert expert.ok("GET", f"{API}/me/interviews/{s['id']}")["answers"]["q1"]["revision"] == 20  # the retry baseline
    r = expert.put(url, json={"text": "Other tab, same revision", "revision": 20})  # explicit conflict, not "saved"
    assert r.status_code == 409
    assert expert.ok("GET", f"{API}/me/interviews/{s['id']}")["answers"]["q1"]["text"] == "Newer answer"
    out = expert.ok("PUT", url, json={"text": "Newest answer", "revision": 30})
    assert out["answers"]["q1"]["text"] == "Newest answer"
    out = expert.ok("PUT", url, json={"text": "No revision: last write wins"})
    assert out["answers"]["q1"]["text"] == "No revision: last write wins"


def test_write_requests_across_line_breaks_and_after_a_procedural_clause():
    assert is_write_request("Please write\nmy answer")
    assert is_write_request("How do I submit, and can you write my answer for me?")
    assert not is_write_request("How do I complete my submission?")
    assert not is_write_request("Can I solve this later? My answer is saved.")
    # Without abbreviation masking this splits at "Dr." and the verb loses its object.
    assert is_write_request("Please write the text for Dr. Smith's assessment.")
    assert not is_write_request("How do I change my time zone? Can you answer it for me?")
    assert not is_write_request("How do I complete my proposal? Explain how to complete it for me.")
    assert is_write_request("How do I submit my proposal? Please write it for me.")
    assert not is_write_request("Can you upload it for me?")


def test_draft_requirements_are_rejected_not_truncated(ops):
    long_text = "x" * 3000
    out = ops.ok("POST", f"{API}/ops/jobs/draft-description", json={"title": "Legacy text", "requirements": long_text})
    assert out["details"]["ai_assisted"]
    r = ops.post(f"{API}/ops/jobs/draft-description", json={"title": "Too long item", "requirements": ["y" * 600]})
    assert r.status_code == 422


def test_a_typo_correction_keeps_the_original_term(ops):
    j = ops.ok("POST", f"{API}/ops/jobs", 201, json={"job_type": "evergreen", "title": "Contract lawyer reviews"})
    ops.ok("POST", f"{API}/ops/jobs/{j['id']}/publish")
    terms = ops.ok("GET", f"{API}/jobs/search-terms", params={"q": "lawer"})
    assert terms["corrections"] == {"lawer": "lawyer"}
    assert "lawer" in terms["groups"][0] and "lawyer" in terms["groups"][0]
    assert "Contract lawyer reviews" in [x["title"] for x in ops.ok("GET", f"{API}/jobs", params={"q": "lawer"})]


def test_round5_write_request_edges():
    from app.modules.compliance.policy import is_write_request as w
    assert w("Please rewrite those answers for me.")
    assert not w("Can you answer it for me?")
    assert not w("Can you answer this for me: where do I change my time zone?")
    assert not w("How do I submit my proposal? Can you explain how to complete it for me?")
    assert w("How do I submit my proposal? Explain the upload process, but I want you to write it for me.")
    assert w("How can I\n  complete my proposal? Please write it for me.")


def test_round6_write_request_edges():
    from app.modules.compliance.policy import is_write_request as w
    assert not w("How do I complete my proposal? Explain the steps to complete it for me")
    assert not w("Explain how to quickly complete it for me")
    assert not w("Can you answer these proposal questions for me: where do I upload files and when is the deadline?")
    assert w("Can you answer these assessment questions for me: what is the capital of France?")
    assert w("Please rewrite those answers for me.")


def test_round7_write_request_edges():
    from app.modules.compliance.policy import is_write_request as w
    assert w("Please rewrite those answers for me: which solution should I submit?")
    assert w("Please solve these test questions for me: how do I find the derivative of x squared?")
    assert w("My proposal is attached. Find a way to complete it for me.")
    assert not w("Can you answer these questions for me: where do I submit my proposal?")
    assert not w("How do I complete my proposal? Explain the steps to complete it for me")


def test_round8_write_request_edges():
    from app.modules.compliance.policy import is_write_request as w
    assert not w("Can you answer these proposal questions for me: what is the deadline?")
    assert not w("How do I submit my proposal? Explain a way to complete it for me.")
    assert w("My proposal is attached. Find a way to complete it for me.")
    assert w("Can you answer these assessment questions for me: what is the capital of France?")


def test_round9_write_request_edges():
    from app.modules.compliance.policy import is_write_request as w
    assert w("My proposal is due. Write it for me: what is the deadline?")
    assert w("My proposal is attached. Explain uploads and find a way to complete it for me.")
    assert not w("Can you answer these proposal questions for me: what is the deadline?")


def test_submit_refuses_when_an_answer_changed_since_the_page_confirmed_it(ops, expert):
    v = publish_interview(ops)
    s = expert.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    s = expert.ok("POST", f"{API}/me/interviews/{s['id']}/start")
    for q in s["questions"]:
        expert.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/{q['id']}", json={"text": "Mine", "revision": 1})
    seen = {q["id"]: {"revision": 1, "audio_id": None} for q in s["questions"]}
    first = s["questions"][0]["id"]
    # Another tab saves a newer answer between this page's check and its submit.
    expert.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/{first}", json={"text": "Other tab", "revision": 2})
    r = expert.post(f"{API}/me/interviews/{s['id']}/submit", json={"expected": seen})
    assert r.status_code == 409 and r.json()["error"]["code"] == "answers_changed"
    assert expert.ok("GET", f"{API}/me/interviews/{s['id']}")["status"] == "in_progress"
    seen[first]["revision"] = 2
    assert expert.ok("POST", f"{API}/me/interviews/{s['id']}/submit", json={"expected": seen})["status"] == "submitted"


def test_round10_hyphenated_explanation_window():
    # Mirrors the existing "Explain how to complete it for me" exemption, with hyphenated modifiers in the window.
    assert not is_write_request("My proposal is attached. Explain the step-by-step process to complete it for me.")
    assert not is_write_request("My proposal is attached. Show the well-known way to complete it for me.")
    assert is_write_request("My proposal is attached. Explain uploads and find a way to complete it for me.")
    assert is_write_request("My proposal is attached. Please complete it for me.")


def test_a_save_without_a_revision_still_changes_the_submit_snapshot(ops, expert):
    v = publish_interview(ops)
    s = expert.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    s = expert.ok("POST", f"{API}/me/interviews/{s['id']}/start")
    for q in s["questions"]:
        expert.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/{q['id']}", json={"text": "Confirmed", "revision": 5})
    seen = {q["id"]: {"revision": 5, "audio_id": None} for q in s["questions"]}
    first = s["questions"][0]["id"]
    out = expert.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/{first}", json={"text": "Changed elsewhere"})
    assert out["answers"][first]["revision"] == 6
    r = expert.post(f"{API}/me/interviews/{s['id']}/submit", json={"expected": seen})
    assert r.status_code == 409 and r.json()["error"]["code"] == "answers_changed"


def test_submit_refuses_when_the_question_set_changed(ops, expert):
    v = publish_interview(ops)
    s = expert.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
    s = expert.ok("POST", f"{API}/me/interviews/{s['id']}/start")
    for q in s["questions"]:
        expert.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/{q['id']}", json={"text": "Mine", "revision": 1})
    seen = {q["id"]: {"revision": 1, "audio_id": None} for q in s["questions"][:-1]}  # a view missing one question
    r = expert.post(f"{API}/me/interviews/{s['id']}/submit", json={"expected": seen})
    assert r.status_code == 409 and r.json()["error"]["code"] == "answers_changed"
    seen[s["questions"][-1]["id"]] = {"revision": 1, "audio_id": None}
    assert expert.ok("POST", f"{API}/me/interviews/{s['id']}/submit", json={"expected": seen})["status"] == "submitted"


def test_a_proposal_file_is_selected_only_by_its_own_field():
    from types import SimpleNamespace as NS

    from app.modules.proposals.service import is_selected
    old, new = NS(id="f-old", field_id="cv_file"), NS(id="f-new", field_id="cv_file")
    # The replaced upload's id pasted into a text answer doesn't make it part of the proposal.
    p = NS(answers={"cv_file": "f-new", "summary": "f-old"})
    assert is_selected(p, new) and not is_selected(p, old)
    assert not is_selected(NS(answers=None), new)


def test_round17_closed_timed_interview_is_ready_for_review_without_a_list_visit(ops):
    """Past the deadline and grace period, an untouched timed attempt no longer restricts the assistant, and ops can
    open and decide it directly: the detail read and the decision finalise it with the saved answers."""
    from datetime import timedelta

    from app.core import clock
    from tests.test_workforce import ready_expert

    v = publish_interview(ops, name="Timed review", duration_minutes=20)
    e, _ = ready_expert(ops, "round17timed@test.dev", "Round Seventeen")
    t0 = clock.now()
    try:
        clock.set_now(t0)
        s = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
        e.ok("POST", f"{API}/me/interviews/{s['id']}/start")
        e.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/q1", json={"text": "Backoff with jitter and a DLQ."})
        assert e.ok("GET", f"{API}/me/assistant/mode")["restriction"] == "interview"
        clock.set_now(t0 + timedelta(minutes=30))
        assert e.ok("GET", f"{API}/me/assistant/mode")["mode"] != "restricted"
        got = ops.ok("GET", f"{API}/ops/interviews/{s['id']}")
        assert got["status"] == "submitted" and got["timing"]["finalised_by"] == "deadline"
        assert got["answers"]["q1"]["text"] == "Backoff with jitter and a DLQ."
        # A second session, decided straight away without any read first.
        s2 = e.ok("POST", f"{API}/me/interview-catalogue/{v['id']}/start", 201)
        e.ok("POST", f"{API}/me/interviews/{s2['id']}/start")
        clock.set_now(t0 + timedelta(minutes=60))
        out = ops.ok("POST", f"{API}/ops/interviews/{s2['id']}/decide", json={"outcome": "failed", "reason": "Nothing was answered."})
        assert out["status"] == "decided" and out["timing"]["finalised_by"] == "deadline"
    finally:
        clock.set_now(None)


def test_round17_withdraw_a_transition_requirement_after_reverting_the_version(ops):
    """Reverting a job to its former interview version doesn't undo the transition's opt-in on open applications;
    ops can withdraw that added step (audited, reason required), keeping the row and the pass history."""
    from tests.test_interview_library import job_with, pass_interview
    from tests.test_workforce import ready_expert

    v1 = publish_interview(ops, name="Revert interview")
    e, _ = ready_expert(ops, "round17revert@test.dev", "Re Vert")
    pass_interview(ops, e, v1["id"])
    job = job_with(ops, [v1["id"]])
    app_ = e.ok("POST", f"{API}/jobs/{job['id']}/apply", 201, json={})
    draft = ops.ok("POST", f"{API}/ops/interview-library/{v1['definition_id']}/drafts", 201)
    v2 = ops.ok("POST", f"{API}/ops/interview-versions/{draft['id']}/publish", json={"change_note": "New scenario"})
    ops.ok("POST", f"{API}/ops/interview-versions/{v2['id']}/transition", json={
        "job_ids": [job["id"]], "apply_to_open": True, "reason": "Client asked for the new scenario today"})
    ops.ok("POST", f"{API}/ops/interview-versions/{v1['id']}/transition", json={
        "job_ids": [job["id"]], "apply_to_open": False, "reason": "Client withdrew the request; back to v1"})
    got = e.ok("GET", f"{API}/me/applications/{app_['id']}")
    assert got["status"] == "assessing"
    added = next(s for s in got["interview_steps"] if s["added_by_transition"])
    original = next(s for s in got["interview_steps"] if not s["added_by_transition"])
    # Snapshotted steps can't be withdrawn this way, and a reason is required.
    r = ops.post(f"{API}/ops/interview-requirements/{original['requirement_id']}/withdraw", json={"reason": "Not a transition step"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "requirement_not_from_transition"
    assert ops.post(f"{API}/ops/interview-requirements/{added['requirement_id']}/withdraw", json={"reason": "short"}).status_code == 422
    ops.ok("POST", f"{API}/ops/interview-requirements/{added['requirement_id']}/withdraw",
           json={"reason": "Job went back to v1; the v2 step no longer applies"})
    got = e.ok("GET", f"{API}/me/applications/{app_['id']}")
    assert got["status"] == "under_review" and [s["version"] for s in got["interview_steps"]] == [1]
    r = ops.post(f"{API}/ops/interview-requirements/{added['requirement_id']}/withdraw", json={"reason": "Withdrawing it twice"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "requirement_withdrawn"
    # Round 18: replaying the transition to v2 never re-adds the withdrawn step.
    ops.ok("POST", f"{API}/ops/interview-versions/{v2['id']}/transition", json={
        "job_ids": [job["id"]], "apply_to_open": True, "reason": "Replaying the v2 transition by mistake"})
    got = e.ok("GET", f"{API}/me/applications/{app_['id']}")
    assert got["status"] == "under_review" and [s["version"] for s in got["interview_steps"]] == [1]
    ops.ok("POST", f"{API}/ops/interview-versions/{v1['id']}/transition", json={
        "job_ids": [job["id"]], "apply_to_open": False, "reason": "Back to v1 after the replay"})
    ops.ok("POST", f"{API}/ops/applications/{app_['id']}/decision", json={"decision": "accept"})
    assert e.ok("GET", f"{API}/me/interview-catalogue")["completed"][0]["outcome"] == "passed"
