"""Defects found in the final release audit (docs/FINAL_HANDOVER.md)."""
from tests.test_workforce import API
from tests.test_project_scope import login, world  # noqa: F401  (fixture)


def _public_job(admin, project_id: str, title: str) -> dict:
    j = admin.ok("POST", f"{API}/ops/jobs", 201, json={"job_type": "project", "title": title, "project_id": project_id,
                                                        "description": "Review model answers for the project team.",
                                                        "skills": ["Python"]})
    admin.ok("POST", f"{API}/ops/jobs/{j['id']}/publish")
    return j


def test_public_job_says_whether_staff_can_open_it_in_ops(world):  # noqa: F811
    admin = world["admin"]
    ja = _public_job(admin, world["A"]["id"], "Atlas reviewer")
    jb = _public_job(admin, world["B"]["id"], "Borealis reviewer")
    ops_a = login("a@ops.dev")
    # The flag matches what GET /ops/jobs/{id} allows, so the page never links to a "Job not found".
    assert ops_a.ok("GET", f"{API}/jobs/{ja['id']}")["can_manage"] is True
    assert ops_a.get(f"{API}/ops/jobs/{ja['id']}").status_code == 200
    assert ops_a.ok("GET", f"{API}/jobs/{jb['id']}")["can_manage"] is False
    assert ops_a.get(f"{API}/ops/jobs/{jb['id']}").status_code == 404
    assert login("none@ops.dev").ok("GET", f"{API}/jobs/{ja['id']}")["can_manage"] is False
    assert admin.ok("GET", f"{API}/jobs/{jb['id']}")["can_manage"] is True
    # Experts never get it.
    assert world["ea"].ok("GET", f"{API}/jobs/{ja['id']}")["can_manage"] is False
    # Evergreen (talent-pool) jobs have no project: only admins and talent.manage holders manage them.
    ev = admin.ok("POST", f"{API}/ops/jobs", 201, json={"job_type": "evergreen", "title": "Pool reviewers",
                                                         "description": "Review model answers for the talent pool.",
                                                         "skills": ["Python"]})
    admin.ok("POST", f"{API}/ops/jobs/{ev['id']}/publish")
    assert ops_a.ok("GET", f"{API}/jobs/{ev['id']}")["can_manage"] is False
    assert ops_a.get(f"{API}/ops/jobs/{ev['id']}").status_code == 404
    assert admin.ok("GET", f"{API}/jobs/{ev['id']}")["can_manage"] is True


def test_jd_draft_commitment_comes_from_the_hours_field_not_the_model(ops, monkeypatch):
    """Live eval (OpenRouter, Haiku 5.5): the model wrote "Pay range GBP 60 to 90 per hour. No minimum work volume is
    guaranteed." into the free-text commitment field in 3 of 5 drafts. Pay and commitment now come from the job's fields."""
    from app.modules.jobs.drafting import JdDraft
    from tests.test_ai_drafts import FakeLLM

    fake = FakeLLM(JdDraft(overview="Review AI triage answers.",
                           commitment="Ongoing evergreen role. Pay range GBP 60 to 90 per hour. No minimum work volume is guaranteed."))
    monkeypatch.setattr("app.modules.ai_usage.service.get_llm", lambda: fake)
    body = {"title": "Clinical reviewers", "skills": ["Clinical safety"], "pay_min": 60, "pay_max": 90, "currency": "GBP",
            "pay_unit": "hour"}
    d = ops.ok("POST", f"{API}/ops/jobs/draft-description", json=body)["details"]
    assert d["commitment"] == ""
    assert "guarantee" not in str(d).lower() and "60" in d["compensation_note"]
    d = ops.ok("POST", f"{API}/ops/jobs/draft-description", json=body | {"weekly_hours": "10-15"})["details"]
    assert d["commitment"] == "10-15"
    d = ops.ok("POST", f"{API}/ops/jobs/draft-description", json=body | {"weekly_hours": "20"})["details"]
    assert d["commitment"] == "About 20 hours a week"
