"""The P0 end-to-end journey across both roles, at the API level."""
from tests.conftest import cv_pdf, drain, make_expert

QUIZ = {
    "name": "Python fundamentals",
    "skill_tags": ["Python"],
    "version": {
        "passing_score": 60, "max_attempts": 2, "time_limit_minutes": 20,
        "questions": [
            {"id": "q1", "type": "mcq", "prompt": "What does len([1,2,3]) return?",
             "options": [{"id": "a", "text": "2"}, {"id": "b", "text": "3"}], "correct": ["b"]},
            {"id": "q2", "type": "multi_select", "prompt": "Which are immutable?",
             "options": [{"id": "a", "text": "tuple"}, {"id": "b", "text": "list"}, {"id": "c", "text": "str"}], "correct": ["a", "c"]},
        ],
    },
}

CV = """Ada Lovelace
Senior Data Engineer
Experience: 2016-present, Acme Analytics. Built Python data pipelines and SQL warehouses.
Worked on RLHF data quality for language models.
Education: MSc Mathematics, University of London."""


def profile_body(name="Ada Lovelace", **extra):
    body = {
        "full_name": name, "phone": "+44 7700 900123", "country": "United Kingdom", "headline": "Senior Data Engineer",
        "summary": "Data engineer", "years_experience": 8,
        "skills": [{"name": "Python", "evidence": "Built Python data pipelines"}, {"name": "sql", "evidence": "SQL warehouses"}],
        "domains": [{"name": "Software engineering", "evidence": "Data engineer"}],
    }
    body.update(extra)
    return body


def setup_job(ops, evergreen=True, project_id=None):
    quiz = ops.ok("POST", "/api/v1/ops/assessments", 201, json=QUIZ)
    job = ops.ok("POST", "/api/v1/ops/jobs", 201, json={
        "job_type": "evergreen" if evergreen else "project", "project_id": project_id,
        "title": "Python Expert (talent pool)", "summary": "Evaluate AI code", "skills": ["Python"],
        "pay_min": 40, "pay_max": 60, "assessment_version_ids": [quiz["latest"]["id"]],
    })
    ops.ok("POST", f"/api/v1/ops/jobs/{job['id']}/publish")
    return quiz, job


def answer_quiz(expert, req_id, correct=True):
    att = expert.ok("POST", f"/api/v1/assessment-requirements/{req_id}/start")
    assert "correct" not in str(att["questions"]), "answer key leaked"
    answers = {"q1": "b", "q2": ["a", "c"]} if correct else {"q1": "a", "q2": ["b"]}
    return expert.ok("POST", f"/api/v1/me/attempts/{att['id']}/submit", json={"answers": answers})


def test_full_journey(ops, expert):
    quiz, job = setup_job(ops)

    # Guest sees the job, with pay and steps
    jobs = expert.ok("GET", "/api/v1/jobs")
    assert jobs[0]["steps"][0]["name"] == "Python fundamentals"

    # Can't apply before confirming a profile
    r = expert.post(f"/api/v1/jobs/{job['id']}/apply", json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "profile_incomplete"

    # Upload CV -> worker parses (unknown CV in fixture mode => keyword extraction, labelled)
    doc = expert.ok("POST", "/api/v1/me/documents/cv", 202, files={"file": ("cv.pdf", cv_pdf(CV), "application/pdf")})
    assert doc["processing_status"] == "queued"
    drain()
    prof = expert.ok("GET", "/api/v1/me/profile")
    assert prof["cv"]["processing_status"] == "manual_required"
    assert prof["extraction"]["source"] == "keyword"
    assert {s["name"] for s in prof["extraction"]["profile"]["skills"]} >= {"Python", "SQL", "RLHF"}

    prof = expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    assert prof["profile_version"] == 1 and {s["name"] for s in prof["skills"]} == {"Python", "SQL"}
    drain()  # embedding

    # Apply -> assessing; take quiz -> auto-pass -> under review
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    assert app["status"] == "assessing"
    res = answer_quiz(expert, app["steps"][0]["requirement_id"])
    assert res["status"] == "passed" and res["final_score"] == 100
    app = expert.ok("GET", f"/api/v1/me/applications/{app['id']}")
    assert app["status"] == "under_review"

    # Ops sees applicant with parsed profile, accepts, sends offer
    applicants = ops.ok("GET", f"/api/v1/ops/jobs/{job['id']}/applications")
    assert applicants[0]["expert"]["full_name"] == "Ada Lovelace"
    ops.ok("POST", f"/api/v1/ops/applications/{app['id']}/decision", json={"decision": "accept"})
    expert_id = applicants[0]["expert"]["id"]
    offer = ops.ok("POST", "/api/v1/ops/offers", 201, json={"expert_id": expert_id, "application_id": app["id"], "rate": 50})

    # Expert accepts offer, submits ID; ops verifies; expert signs MSA
    expert.ok("POST", f"/api/v1/me/offers/{offer['id']}/respond", json={"accept": True})
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    idv = expert.ok("POST", "/api/v1/me/identity", 201, files={"file": ("passport.png", png, "image/png")}, data={"document_type": "passport"})
    board = ops.ok("GET", "/api/v1/ops/onboarding")
    assert board[0]["stage"] == "identity" and board[0]["pending_identity"]
    ops.ok("POST", f"/api/v1/ops/identity/{idv['id']}/review", json={"verify": True})
    onb = expert.ok("GET", "/api/v1/me/onboarding")
    assert onb["blockers"] == [{"code": "msa_not_signed", "message": "MSA not signed"}]
    r = expert.post("/api/v1/me/contracts/sign", json={"template_id": onb["msa"]["template"]["id"], "typed_name": "Ada", "consent": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "name_mismatch"
    expert.ok("POST", "/api/v1/me/contracts/sign", 201, json={"template_id": onb["msa"]["template"]["id"], "typed_name": "ada lovelace", "consent": True})
    assert expert.ok("GET", "/api/v1/me/onboarding")["ready"] is True

    # Ops creates a project, sees ranked match with reasons, invites, expert accepts, ops assigns
    project = ops.ok("POST", "/api/v1/ops/projects", 201, json={
        "name": "Code review for LLM training", "client_name": "Frontier Lab", "capacity": 1,
        "mandatory_skills": ["Python"], "preferred_skills": ["SQL", "Rust"], "domains": ["Software engineering"],
    })
    drain()
    matches = ops.ok("GET", f"/api/v1/ops/projects/{project['id']}/matches")
    top = matches["results"][0]
    assert top["name"] == "Ada Lovelace" and top["eligible"] and top["readiness"] == "ready_to_staff"
    assert any("Passed 'Python fundamentals'" in r["text"] for r in top["reasons"])
    m = ops.ok("POST", f"/api/v1/ops/projects/{project['id']}/invitations", 201, json={"expert_id": expert_id, "rate": 55})
    r = ops.post(f"/api/v1/ops/memberships/{m['id']}/assign")
    assert r.status_code == 409 and r.json()["error"]["blocked_by"][0]["code"] == "terms_not_accepted"
    expert.ok("POST", f"/api/v1/me/invitations/{m['id']}/respond", json={"accept": True})
    m = ops.ok("POST", f"/api/v1/ops/memberships/{m['id']}/assign")
    assert m["status"] == "assigned"
    mine = expert.ok("GET", "/api/v1/me/projects")
    assert mine[0]["status"] == "assigned" and mine[0]["project_name"] == "Code review for LLM training"

    # Expert record shows full history
    rec = ops.ok("GET", f"/api/v1/ops/experts/{expert_id}")
    actions = {e["action"] for e in rec["timeline"]}
    assert {"applied", "attempt_decided", "offer_accepted", "identity_verified", "msa_signed", "invited"} <= actions

    # Re-sourcing: second job with the same assessment -> one-click apply, step carried over
    job2 = ops.ok("POST", "/api/v1/ops/jobs", 201, json={
        "job_type": "evergreen", "title": "Python reviewer (urgent)", "assessment_version_ids": [quiz["latest"]["id"]]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job2['id']}/publish")
    assert expert.ok("GET", f"/api/v1/jobs/{job2['id']}")["steps"][0]["carried_over"] is True
    app2 = expert.ok("POST", f"/api/v1/jobs/{job2['id']}/apply", 201, json={})
    assert app2["status"] == "under_review" and app2["steps"][0]["carried_over"]


def test_expert_cannot_use_ops_api(expert):
    assert expert.get("/api/v1/ops/dashboard").status_code == 403
    assert expert.post("/api/v1/ops/jobs", json={}).status_code in (403, 422)


def test_csrf_header_required(expert):
    expert.c.headers.pop("X-Requested-With")
    assert expert.post("/api/v1/auth/logout").status_code == 403


def test_attempt_limit_and_auto_reject(ops, expert):
    _, job = setup_job(ops)
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    req = app["steps"][0]["requirement_id"]
    assert answer_quiz(expert, req, correct=False)["status"] == "failed"
    assert expert.ok("GET", f"/api/v1/me/applications/{app['id']}")["status"] == "assessing"
    assert answer_quiz(expert, req, correct=False)["status"] == "failed"
    app = expert.ok("GET", f"/api/v1/me/applications/{app['id']}")
    assert app["status"] == "rejected" and app["steps"][0]["status"] == "failed"
    r = expert.post(f"/api/v1/assessment-requirements/{req}/start")
    assert r.status_code == 409


def test_duplicate_application_blocked(ops, expert):
    _, job = setup_job(ops)
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    r = expert.post(f"/api/v1/jobs/{job['id']}/apply", json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_applied"


def test_new_assessment_version_does_not_carry_over(ops, expert):
    quiz, job = setup_job(ops)
    expert.ok("PUT", "/api/v1/me/profile", json=profile_body())
    app = expert.ok("POST", f"/api/v1/jobs/{job['id']}/apply", 201, json={})
    answer_quiz(expert, app["steps"][0]["requirement_id"])
    v2 = ops.ok("POST", f"/api/v1/ops/assessments/{quiz['id']}/versions", 201, json=QUIZ["version"])
    job2 = ops.ok("POST", "/api/v1/ops/jobs", 201, json={"job_type": "evergreen", "title": "Needs v2",
                                                          "assessment_version_ids": [v2["latest"]["id"]]})
    ops.ok("POST", f"/api/v1/ops/jobs/{job2['id']}/publish")
    app2 = expert.ok("POST", f"/api/v1/jobs/{job2['id']}/apply", 201, json={})
    assert app2["status"] == "assessing" and not app2["steps"][0]["carried_over"]


def test_capacity_and_removal_keeps_history(ops):
    experts = []
    for i, name in enumerate(["Grace Hopper", "Alan Turing"]):
        e = make_expert(f"e{i}@test.dev", name)
        e.ok("PUT", "/api/v1/me/profile", json=profile_body(name=name, phone=f"+1 555 000 00{i}"))
        experts.append(e)
    ids = []
    for e in experts:
        eid = e.ok("GET", "/api/v1/auth/me")["expert_id"]
        ids.append(eid)
        o = ops.ok("POST", "/api/v1/ops/offers", 201, json={"expert_id": eid})
        e.ok("POST", f"/api/v1/me/offers/{o['id']}/respond", json={"accept": True})
        idv = e.ok("POST", "/api/v1/me/identity", 201, files={"file": ("id.pdf", b"%PDF-1.4 x" + eid.encode(), "application/pdf")})
        ops.ok("POST", f"/api/v1/ops/identity/{idv['id']}/review", json={"verify": True})
        t = e.ok("GET", "/api/v1/me/onboarding")["msa"]["template"]["id"]
        name = e.ok("GET", "/api/v1/auth/me")["full_name"]
        e.ok("POST", "/api/v1/me/contracts/sign", 201, json={"template_id": t, "typed_name": name, "consent": True})
    p = ops.ok("POST", "/api/v1/ops/projects", 201, json={"name": "Tiny project", "capacity": 1})
    ms = []
    for e, eid in zip(experts, ids):
        m = ops.ok("POST", f"/api/v1/ops/projects/{p['id']}/invitations", 201, json={"expert_id": eid, "rate": 40})
        e.ok("POST", f"/api/v1/me/invitations/{m['id']}/respond", json={"accept": True})
        ms.append(m)
    ops.ok("POST", f"/api/v1/ops/memberships/{ms[0]['id']}/assign")
    r = ops.post(f"/api/v1/ops/memberships/{ms[1]['id']}/assign")
    assert r.status_code == 409 and any(b["code"] == "capacity_full" for b in r.json()["error"]["blocked_by"])
    r = ops.post(f"/api/v1/ops/memberships/{ms[0]['id']}/end", json={"action": "remove"})
    assert r.status_code == 422  # reason required
    ops.ok("POST", f"/api/v1/ops/memberships/{ms[0]['id']}/end", json={"action": "remove", "reason": "Client reduced scope"})
    ops.ok("POST", f"/api/v1/ops/memberships/{ms[1]['id']}/assign")
    rec = ops.ok("GET", f"/api/v1/ops/experts/{ids[0]}")
    assert rec["memberships"][0]["status"] == "removed" and rec["memberships"][0]["end_reason"] == "Client reduced scope"


def test_duplicate_signals(ops):
    a = make_expert("jane.doe@gmail.com", "Jane Doe")
    make_expert("janedoe+2@gmail.com", "Jane D")
    pdf = cv_pdf(CV)
    a.ok("POST", "/api/v1/me/documents/cv", 202, files={"file": ("cv.pdf", pdf, "application/pdf")})
    eid = a.ok("GET", "/api/v1/auth/me")["expert_id"]
    rec = ops.ok("GET", f"/api/v1/ops/experts/{eid}")
    assert any(s["kind"] == "similar_email" for s in rec["integrity_signals"])
