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
