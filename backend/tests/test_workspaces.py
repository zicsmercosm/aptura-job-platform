"""PR #5: application workspace, Project Hub workspace, account settings and notification preferences."""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.notifications.models import Notification
from tests.conftest import accept_invitation, make_expert
from tests.test_journey import answer_quiz, profile_body, setup_job
from tests.test_workforce import ready_expert

API = "/api/v1"


def test_application_workspace_is_scoped_and_honest(ops, expert):
    quiz, job = setup_job(ops)
    expert.ok("PUT", f"{API}/me/profile", json=profile_body())
    app = expert.ok("POST", f"{API}/jobs/{job['id']}/apply", 201, json={})
    w = expert.ok("GET", f"{API}/me/applications/{app['id']}/workspace")
    assert w["application"]["status"] == "assessing"
    assert w["evergreen_note"] and w["project"] is None  # no invented project for a talent-pool job
    assert w["compensation"]["advertised"]["label"].startswith("Advertised")
    assert w["compensation"]["offer"] is None and "not a guarantee" in w["compensation"]["note"]
    assert w["next_action"]["label"].startswith("Complete the assessment")
    assert w["referral"]["create"].endswith(job["id"])
    assert "correct" not in str(w["assessments"])  # no answer keys

    answer_quiz(expert, app["steps"][0]["requirement_id"])
    w = expert.ok("GET", f"{API}/me/applications/{app['id']}/workspace")
    assert w["application"]["status"] == "under_review" and w["next_action"]["link"] is None
    assert isinstance(w["application"]["timeline"], list)

    other = make_expert("other@test.dev", "Other Person")
    assert other.get(f"{API}/me/applications/{app['id']}/workspace").status_code == 404


def test_no_referral_link_for_invite_only_jobs(ops, expert):
    _, job = setup_job(ops)
    expert.ok("PUT", f"{API}/me/profile", json=profile_body())
    app = expert.ok("POST", f"{API}/jobs/{job['id']}/apply", 201, json={})
    body = {k: job[k] for k in ("job_type", "title", "summary", "skills", "pay_min", "pay_max")} | {
        "assessment_version_ids": [s["version_id"] for s in job["steps"]]}
    ops.ok("PUT", f"{API}/ops/jobs/{job['id']}", json=body | {"visibility": "invite_only"})
    w = expert.ok("GET", f"{API}/me/applications/{app['id']}/workspace")
    assert w["referral"] is None


def test_project_workspace_audiences_and_terms_history(ops):
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Hub project", "capacity": 5, "payment_frequency": "weekly"})
    ops.ok("POST", f"{API}/ops/projects/{p['id']}/hub", 201, json={"kind": "introduction", "title": "Welcome", "body": "About", "audience": "invitees"})
    ops.ok("POST", f"{API}/ops/projects/{p['id']}/hub", 201, json={"kind": "training", "title": "Labelling training", "body": "Module 1"})
    member, mid = ready_expert(ops, "m@test.dev", "Member Person")
    m = ops.ok("POST", f"{API}/ops/projects/{p['id']}/invitations", 201, json={"expert_id": mid, "rate": 40, "weekly_hours": 10})

    w = member.ok("GET", f"{API}/me/projects/{p['id']}/workspace")
    assert w["membership"]["audience"] == "applicant" and w["earnings"]["available"] is False
    assert set(w["resources"]) == {"introduction"}  # team-only training hidden from invitees
    assert w["terms"]["current"]["status"] == "offered" and "not a guarantee" in w["terms"]["note"]
    scopes = {c["scope"] for c in w["onboarding"]["checklist"]}
    assert scopes == {"platform", "project"}

    accept_invitation(member, m["id"])
    ops.ok("POST", f"{API}/ops/memberships/{m['id']}/assign")
    w = member.ok("GET", f"{API}/me/projects/{p['id']}/workspace")
    assert w["membership"]["audience"] == "team" and w["earnings"]["available"] is True
    assert "training" in w["resources"]
    assert w["terms"]["current"]["status"] == "accepted" and w["terms"]["history"][0]["rate"] == "40.00"

    outsider, _ = ready_expert(ops, "o@test.dev", "Outside Person")
    assert outsider.get(f"{API}/me/projects/{p['id']}/workspace").status_code == 404


def test_account_settings_and_password_change(ops):
    a = ops.ok("GET", f"{API}/auth/account")
    assert a["theme"] == "system" and "application_" in a["notifications"]["kinds"]
    bad = ops.put(f"{API}/auth/account", json={"full_name": "Olivia Ops", "timezone": "Mars/Base"})
    assert bad.status_code == 422
    assert ops.put(f"{API}/auth/account", json={"full_name": "Olivia Ops", "roles": ["admin"]}).status_code == 422  # no role changes
    a = ops.ok("PUT", f"{API}/auth/account", json={"full_name": "Olivia Ops", "timezone": "europe/london", "theme": "dark",
                                                    "notifications": {"muted": ["application_"]}})
    assert a["timezone"] == "Europe/London" and a["theme"] == "dark"

    # Muted kinds are not delivered to this ops user.
    _, job = setup_job(ops)
    e = make_expert()
    e.ok("PUT", f"{API}/me/profile", json=profile_body())
    e.ok("POST", f"{API}/jobs/{job['id']}/apply", 201, json={})
    with SessionLocal() as db:
        from app.modules.auth.models import User
        ops_id = db.scalar(select(User.id).where(User.email == "ops@test.dev"))
        kinds = set(db.scalars(select(Notification.kind).where(Notification.user_id == ops_id)).all())
    assert not any(k.startswith("application_") for k in kinds)

    from tests.conftest import Api
    second = Api()
    second.ok("POST", f"{API}/auth/login", json={"email": "ops@test.dev", "password": "password123"})
    assert ops.post(f"{API}/auth/password", json={"current_password": "wrong", "new_password": "a-new-long-password"}).status_code == 401
    assert ops.post(f"{API}/auth/password", json={"current_password": "password123", "new_password": "short"}).status_code == 422
    r = ops.ok("POST", f"{API}/auth/password", json={"current_password": "password123", "new_password": "a-new-long-password"})
    assert r["other_sessions_signed_out"] >= 1
    assert ops.get(f"{API}/auth/account").status_code == 200  # this session stays signed in
    assert second.get(f"{API}/auth/account").status_code == 401
