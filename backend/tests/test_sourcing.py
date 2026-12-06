"""Milestone 3: job visibility, invitations, links that never bypass access, attribution and the funnel."""
from tests.conftest import Api
from tests.test_journey import profile_body

API = "/api/v1"


def job(ops, title, visibility="public", skills=("Python",)):
    j = ops.ok("POST", f"{API}/ops/jobs", 201, json={
        "job_type": "evergreen", "title": title, "summary": "Evaluate model output", "skills": list(skills),
        "pay_min": 40, "pay_max": 60, "visibility": visibility,
    })
    ops.ok("POST", f"{API}/ops/jobs/{j['id']}/publish")
    return j


def expert(email, name, ref=None):
    e = Api()
    body = {"email": email, "password": "password123", "full_name": name}
    if ref:
        body["ref"] = ref
    e.ok("POST", f"{API}/auth/register", 201, json=body)
    e.ok("PUT", f"{API}/me/profile", json=profile_body(name=name, phone=f"+44 7700 9{abs(hash(email)) % 100000:05d}"))
    return e, e.ok("GET", f"{API}/auth/me")["expert_id"]


def make_internal(ops, e, eid):
    o = ops.ok("POST", f"{API}/ops/offers", 201, json={"expert_id": eid})
    e.ok("POST", f"{API}/me/offers/{o['id']}/respond", json={"accept": True})


def titles(client):
    return {j["title"] for j in client.ok("GET", f"{API}/jobs")}


def test_visibility_enforced_for_list_detail_and_apply(ops):
    pub, internal, private = job(ops, "Public role"), job(ops, "Internal role", "internal"), job(ops, "Private role", "invite_only")
    guest = Api()
    outsider, _ = expert("out@test.dev", "Outside Person")
    insider, iid = expert("in@test.dev", "Inside Person")
    make_internal(ops, insider, iid)
    invited, vid = expert("inv@test.dev", "Invited Person")

    assert titles(guest) == {"Public role"}
    assert titles(outsider) == {"Public role"}
    assert titles(insider) == {"Public role", "Internal role"}
    for client in (guest, outsider, insider):
        assert client.get(f"{API}/jobs/{private['id']}").status_code == 404
    assert guest.get(f"{API}/jobs/{internal['id']}").status_code == 404
    assert outsider.post(f"{API}/jobs/{internal['id']}/apply", json={}).status_code == 404
    assert insider.post(f"{API}/jobs/{private['id']}/apply", json={}).status_code == 404

    ops.ok("POST", f"{API}/ops/jobs/{private['id']}/invitations", 201, json={"expert_ids": [vid], "message": "Your RLHF work fits"})
    assert titles(invited) == {"Public role", "Private role"}
    detail = invited.ok("GET", f"{API}/jobs/{private['id']}")
    assert detail["visibility"] == "invite_only"
    assert ops.ok("GET", f"{API}/ops/jobs/{private['id']}/invitations")[0]["status"] == "viewed"
    invited.ok("POST", f"{API}/jobs/{private['id']}/apply", 201, json={})

    # Revoking an unused invitation removes access again.
    ops.ok("POST", f"{API}/ops/jobs/{private['id']}/invitations", 201, json={"expert_ids": [iid]})
    inv = next(i for i in ops.ok("GET", f"{API}/ops/jobs/{private['id']}/invitations") if i["expert_id"] == iid)
    ops.ok("POST", f"{API}/ops/job-invitations/{inv['id']}/revoke")
    assert insider.get(f"{API}/jobs/{private['id']}").status_code == 404
    assert ops.ok("GET", f"{API}/ops/jobs/{private['id']}")["visibility"] == "invite_only"
    assert pub["visibility"] == "public"


def test_links_never_bypass_access(ops):
    private = job(ops, "Private role", "invite_only")
    internal = job(ops, "Internal role", "internal")
    link = ops.ok("POST", f"{API}/ops/campaign-links", 201, json={"job_id": private["id"], "channel": "agency", "label": "Agency A", "agency_name": "Acme Talent"})
    ilink = ops.ok("POST", f"{API}/ops/campaign-links", 201, json={"job_id": internal["id"], "channel": "inbound", "label": "Newsletter"})
    assert len(link["code"]) >= 20
    guest = Api()
    r = guest.ok("GET", f"{API}/links/{link['code']}", headers={"X-Visitor-Id": "browser-abc-123"})
    assert r["job_id"] is None and r["requires_sign_in"] is True
    assert guest.ok("GET", f"{API}/links/{ilink['code']}")["job_id"] is None
    e, _ = expert("agency@test.dev", "Agency Candidate", ref=link["code"])
    assert e.ok("GET", f"{API}/links/{link['code']}")["job_id"] is None
    r = e.post(f"{API}/jobs/{private['id']}/apply", json={"ref": link["code"]})
    assert r.status_code == 404
    assert guest.get(f"{API}/links/not-a-real-code").status_code == 404
    ops.ok("POST", f"{API}/ops/campaign-links/{ilink['id']}/deactivate")
    assert guest.get(f"{API}/links/{ilink['code']}").status_code == 404
    # Experts can't refer invite-only roles or roles they can't see.
    assert e.post(f"{API}/me/referral-links/{private['id']}").status_code == 404
    assert e.post(f"{API}/me/referral-links/{internal['id']}").status_code == 404


def test_attribution_precedence_and_funnel(ops):
    role = job(ops, "Python reviewer")
    other = job(ops, "Other agency role")
    agency = ops.ok("POST", f"{API}/ops/campaign-links", 201, json={"job_id": other["id"], "channel": "agency", "label": "General agency", "agency_name": "Acme Talent"})
    a, _ = expert("a@test.dev", "Agency Signup", ref=agency["code"])     # sign-up via another job's agency link, finds this one in the pool
    referrer, _ = expert("ref@test.dev", "Referrer Person")
    rl = referrer.ok("POST", f"{API}/me/referral-links/{role['id']}", 201)
    assert referrer.ok("POST", f"{API}/me/referral-links/{role['id']}", 201)["code"] == rl["code"]  # one per expert/job
    b, _ = expert("b@test.dev", "Referred Person")
    c, cid = expert("c@test.dev", "Invited Person")
    d, _ = expert("d@test.dev", "Inbound Person")

    guest = Api()
    for vid in ("visitor-0001", "visitor-0001", "visitor-0002"):
        guest.ok("GET", f"{API}/links/{rl['code']}", headers={"X-Visitor-Id": vid})

    ops.ok("POST", f"{API}/ops/jobs/{role['id']}/invitations", 201, json={"expert_ids": [cid]})
    a.ok("POST", f"{API}/jobs/{role['id']}/apply", 201, json={})
    b.ok("POST", f"{API}/jobs/{role['id']}/apply", 201, json={"ref": rl["code"]})
    c.ok("POST", f"{API}/jobs/{role['id']}/apply", 201, json={"ref": rl["code"]})  # invitation wins over the link
    d.ok("POST", f"{API}/jobs/{role['id']}/apply", 201, json={"ref": "forged-code-xyz"})
    referrer.ok("POST", f"{API}/jobs/{role['id']}/apply", 201, json={"ref": rl["code"]})  # own link never counts

    f = ops.ok("GET", f"{API}/ops/jobs/{role['id']}/funnel")
    ch = f["channels"]
    # Credit per job: whoever brought the expert to it. The sign-up agency gets nothing for a pool application.
    assert (ch["agency"]["applied"], ch["referral"]["applied"], ch["outbound"]["applied"], ch["inbound"]["applied"]) == (0, 1, 1, 3)
    assert ch["referral"]["visits"] == 2  # unique browsers per day
    # No assessments on this job, so every application went straight to review: a recorded status change.
    assert f["total"]["reached_review"] == 5 and f["total"]["accepted"] == 0
    assert f["invitations_sent"] == 1
    links = {x["label"]: x for x in ops.ok("GET", f"{API}/ops/sourcing")["links"]}
    assert links["General agency"]["signups"] == 1 and links["Referral by Referrer Person"]["applications"] == 1


def test_recommendations_and_invitations_are_per_account(ops):
    py = job(ops, "Python evaluator", skills=("Python", "SQL"))
    job(ops, "Clinical reviewer", skills=("Clinical medicine",))
    private = job(ops, "Private RLHF", "invite_only", skills=("RLHF",))
    job(ops, "Internal SQL", "internal", skills=("SQL",))
    e, eid = expert("rec@test.dev", "Rec Person")
    other, _ = expert("other@test.dev", "Other Person")
    ops.ok("POST", f"{API}/ops/jobs/{private['id']}/invitations", 201, json={"expert_ids": [eid]})

    recs = e.ok("GET", f"{API}/me/recommendations")
    assert [r["title"] for r in recs] == ["Private RLHF", "Python evaluator"]
    assert recs[0]["invited"] and recs[1]["matched_skills"] == ["python", "sql"]
    assert [r["title"] for r in other.ok("GET", f"{API}/me/recommendations")] == ["Python evaluator"]

    inv = e.ok("GET", f"{API}/me/job-invitations")[0]
    assert other.post(f"{API}/me/job-invitations/{inv['id']}/decline").status_code == 404
    e.ok("POST", f"{API}/me/job-invitations/{inv['id']}/decline")
    assert "Private RLHF" not in [r["title"] for r in e.ok("GET", f"{API}/me/recommendations")]
    # Declining ends access to the invite-only job everywhere, not just in recommendations.
    assert "Private RLHF" not in [j["title"] for j in e.ok("GET", f"{API}/jobs")]
    assert e.get(f"{API}/jobs/{private['id']}").status_code == 404

    sugg = ops.ok("GET", f"{API}/ops/jobs/{py['id']}/suggested-experts")
    assert {s["name"] for s in sugg} == {"Rec Person", "Other Person"} and sugg[0]["matched_skills"] == ["python", "sql"]
    e.ok("POST", f"{API}/jobs/{py['id']}/apply", 201, json={})
    assert {s["name"] for s in ops.ok("GET", f"{API}/ops/jobs/{py['id']}/suggested-experts")} == {"Other Person"}



def test_credit_goes_to_whoever_brought_the_expert_to_this_job(ops):
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.modules.sourcing.models import Attribution

    pool_role, agency_role, own_role = job(ops, "Pool role"), job(ops, "Agency role"), job(ops, "Own link role")
    signup_role = job(ops, "Signup role")
    general = ops.post(f"{API}/ops/campaign-links", json={"channel": "agency", "label": "No job", "agency_name": "Signup Talent"})
    assert general.status_code == 422 and general.json()["error"]["code"] == "job_required"  # no referral without a job
    signup_agency = ops.ok("POST", f"{API}/ops/campaign-links", 201, json={"job_id": signup_role["id"], "channel": "agency", "label": "Agency S", "agency_name": "Signup Talent"})
    role_agency = ops.ok("POST", f"{API}/ops/campaign-links", 201, json={"job_id": agency_role["id"], "channel": "agency", "label": "Agency J", "agency_name": "Job Talent"})
    e, eid = expert("credit@test.dev", "Credit Person", ref=signup_agency["code"])
    e.ok("POST", f"{API}/jobs/{pool_role['id']}/apply", 201, json={})  # found in the pool: no credit, sign-up agency ignored
    e.ok("POST", f"{API}/jobs/{agency_role['id']}/apply", 201, json={"ref": role_agency["code"]})
    own = e.ok("POST", f"{API}/me/referral-links/{own_role['id']}", 201)
    e.ok("POST", f"{API}/jobs/{own_role['id']}/apply", 201, json={"ref": own["code"]})  # own link never counts
    channel = {r["id"]: ops.ok("GET", f"{API}/ops/jobs/{r['id']}/funnel")["channels"] for r in (pool_role, agency_role, own_role)}
    assert channel[pool_role["id"]]["inbound"]["applied"] == 1 and channel[pool_role["id"]]["agency"]["applied"] == 0
    assert channel[agency_role["id"]]["agency"]["applied"] == 1
    assert channel[own_role["id"]]["inbound"]["applied"] == 1 and channel[own_role["id"]]["referral"]["applied"] == 0
    links = {x["label"]: x for x in ops.ok("GET", f"{API}/ops/sourcing")["links"]}
    assert links["Agency S"]["applications"] == 0 and links["Agency J"]["applications"] == 1
    # Signed up through the Signup role's link: applying to that job later credits the agency, even when the
    # application came through a general campaign link (which only reports).
    campaign = ops.ok("POST", f"{API}/ops/campaign-links", 201, json={"channel": "inbound", "label": "Newsletter"})
    e.ok("POST", f"{API}/jobs/{signup_role['id']}/apply", 201, json={"ref": campaign["code"]})
    assert ops.ok("GET", f"{API}/ops/jobs/{signup_role['id']}/funnel")["channels"]["agency"]["applied"] == 1
    with SessionLocal() as db:
        notes = set(db.scalars(select(Attribution.note).where(Attribution.job_id.is_not(None))))
    assert {"found in the pool: no referral credit", "own referral link not counted"} <= notes


def test_project_credit_follows_the_invitation_or_link(ops):
    import uuid

    from app.core.db import SessionLocal
    from app.modules.projects.models import ProjectMembership
    from app.modules.sourcing.service import membership_credit

    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Credit project", "capacity": 5})
    _, eid = expert("proj@test.dev", "Project Person")
    m = ops.ok("POST", f"{API}/ops/projects/{p['id']}/invitations", 201, json={"expert_id": eid, "role": "Reviewer", "rate": "30", "currency": "GBP"})
    with SessionLocal() as db:
        credit = membership_credit(db, db.get(ProjectMembership, uuid.UUID(m["id"])))
    assert credit["channel"] == "outbound" and credit["via"] == "project_invitation" and credit["credited_to"]
    detail = ops.ok("GET", f"{API}/ops/projects/{p['id']}")
    assert detail["memberships"][0]["credit"]["channel"] == "outbound"

    # A later application to one of the project's jobs doesn't replace the invitation's credit.
    role = job(ops, "Project role")
    with SessionLocal() as db:
        from app.modules.jobs.models import Job
        j = db.get(Job, uuid.UUID(role["id"]))
        j.job_type, j.project_id = "project", uuid.UUID(p["id"])
        db.commit()
    pe = Api()
    pe.ok("POST", f"{API}/auth/login", json={"email": "proj@test.dev", "password": "password123"})
    pe.ok("POST", f"{API}/jobs/{role['id']}/apply", 201, json={})
    with SessionLocal() as db:
        assert membership_credit(db, db.get(ProjectMembership, uuid.UUID(m["id"])))["via"] == "project_invitation"

    # An earlier application through a general campaign link leads to the membership but credits nobody.
    campaign = ops.ok("POST", f"{API}/ops/campaign-links", 201, json={"channel": "inbound", "label": "Project newsletter"})
    ce, ceid = expert("camp@test.dev", "Campaign Person")
    ce.ok("POST", f"{API}/jobs/{role['id']}/apply", 201, json={"ref": campaign["code"]})
    m2 = ops.ok("POST", f"{API}/ops/projects/{p['id']}/invitations", 201, json={"expert_id": ceid, "role": "Reviewer", "rate": "30", "currency": "GBP"})
    with SessionLocal() as db:
        credit = membership_credit(db, db.get(ProjectMembership, uuid.UUID(m2["id"])))
    assert credit["via"] == "application" and credit["credited_to"] is None
