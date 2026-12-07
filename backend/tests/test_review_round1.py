"""PR #5 review fixes: interview links change only via the audited transition once people are involved, live jobs keep
the AI review gate, the draft endpoint takes the editor's payload, and protected example questions can't be published."""
from tests.test_interview_library import interview_body, job_with, publish_interview
from tests.test_journey import profile_body

API = "/api/v1"


def test_job_interviews_change_only_through_transition_after_applications(ops, expert):
    v1 = publish_interview(ops)
    other = publish_interview(ops, name="Second interview")
    job = job_with(ops, [v1["id"]])
    body = ops.ok("GET", f"{API}/ops/jobs/{job['id']}")
    put = {"job_type": "evergreen", "title": body["title"], "assessment_version_ids": [],
           "interview_version_ids": [v1["id"], other["id"]]}
    ops.ok("PUT", f"{API}/ops/jobs/{job['id']}", json=put)  # nobody has applied: a plain edit is fine
    expert.ok("PUT", f"{API}/me/profile", json=profile_body())
    expert.ok("POST", f"{API}/jobs/{job['id']}/apply", 201, json={})
    r = ops.put(f"{API}/ops/jobs/{job['id']}", json=put | {"interview_version_ids": [v1["id"]]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "use_interview_transition"
    ops.ok("PUT", f"{API}/ops/jobs/{job['id']}", json=put)  # unchanged list is still accepted


def test_live_job_keeps_the_ai_review_gate(ops):
    job = ops.ok("POST", f"{API}/ops/jobs", 201, json={"job_type": "evergreen", "title": "Gate check"})
    ops.ok("POST", f"{API}/ops/jobs/{job['id']}/publish")
    put = {"job_type": "evergreen", "title": "Gate check", "assessment_version_ids": [],
           "details": {"overview": "AI text", "ai_assisted": True, "human_reviewed": False}}
    r = ops.put(f"{API}/ops/jobs/{job['id']}", json=put)
    assert r.status_code == 409 and r.json()["error"]["code"] == "ai_draft_unreviewed"
    put["details"]["human_reviewed"] = True
    ops.ok("PUT", f"{API}/ops/jobs/{job['id']}", json=put)


def test_draft_description_accepts_the_editor_payload(ops):
    out = ops.ok("POST", f"{API}/ops/jobs/draft-description", json={
        "title": "Clinical reviewers", "requirements": ["GMC registration", "5 years in A&E"], "weekly_hours": "10–20 h/week",
        "skills": ["Clinical safety"], "assessment_version_ids": [], "interview_version_ids": []})
    assert out["details"]["ai_assisted"] and out["details"]["commitment"] == "10–20 h/week"


def test_protected_example_questions_block_publication(ops):
    body = interview_body(name="Adaptive check", adaptive=True, max_followups=1)
    body["version"]["example_questions"] = ["How old were you when you started coding?"]
    d = ops.ok("POST", f"{API}/ops/interview-library", 201, json=body)
    r = ops.post(f"{API}/ops/interview-versions/{d['versions'][0]['id']}/publish")
    assert r.status_code == 422 and "protected characteristic" in r.json()["error"]["message"]
