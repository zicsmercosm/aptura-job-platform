"""PR 6, CodeRabbit round 3: regressions for decision authorization (every project a decision can change, and void and
adjust too), interview declarations in the ops view and their request limit, the staffing compensation snapshot,
acceptance after a request shrank, and withdrawing just after an offer's deadline."""
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from tests.test_pr6_round2 import _two_projects_sharing_an_interview
from tests.test_project_scope import assign_ops, login, world  # noqa: F401  (fixture)
from tests.test_staffing_interest import _publish_policy, card, member, request
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)
from tests.test_workforce import NEXT, WED

API = "/api/v1"


# --- Decisions: every project they can change -----------------------------------------------------------------------

def test_reviewing_an_attempt_needs_every_project_with_a_requirement_on_its_version(world):
    """A review re-points requirements on the version even when another attempt satisfied them (e.g. an expired pass),
    so ops who manage only the attempt's own project can't decide it."""
    from app.modules.access.resolve import decision_projects_of_attempt, projects_of_attempt
    from app.modules.assessments.models import AssessmentAttempt, AssessmentRequirement
    from app.modules.applications.models import Application
    from tests.test_journey import answer_quiz, setup_job

    admin, e2 = world["admin"], world["e2"]
    quiz, job_a = setup_job(admin, evergreen=False, project_id=world["A"]["id"])
    job_b = admin.ok("POST", f"{API}/ops/jobs", 201, json={
        "job_type": "project", "project_id": world["B"]["id"], "title": "Python Expert (Borealis)", "summary": "Evaluate AI code",
        "skills": ["Python"], "pay_min": 40, "pay_max": 60, "assessment_version_ids": [quiz["latest"]["id"]]})
    admin.ok("POST", f"{API}/ops/jobs/{job_b['id']}/publish")
    app_a = e2.ok("POST", f"{API}/jobs/{job_a['id']}/apply", 201, json={})
    e2.ok("POST", f"{API}/jobs/{job_b['id']}/apply", 201, json={})
    answer_quiz(e2, app_a["steps"][0]["requirement_id"], correct=True)
    eid = uuid.UUID(world["id2"])
    with SessionLocal() as db:
        att = db.scalar(select(AssessmentAttempt).where(AssessmentAttempt.expert_id == eid))
        # Borealis's step is satisfied by an older pass, not this attempt.
        older = AssessmentAttempt(expert_id=eid, version_id=att.version_id, attempt_no=0, status="passed",
                                  started_at=clock.now() - timedelta(days=400), submitted_at=clock.now() - timedelta(days=400),
                                  valid_until=clock.now() - timedelta(days=35))
        db.add(older)
        db.flush()
        req_b = db.scalar(select(AssessmentRequirement).join(Application, Application.id == AssessmentRequirement.application_id)
                          .where(Application.job_id == uuid.UUID(job_b["id"])))
        req_b.status, req_b.satisfying_attempt_id = "satisfied", older.id
        db.commit()
        a, b = uuid.UUID(world["A"]["id"]), uuid.UUID(world["B"]["id"])
        assert projects_of_attempt(db, att) == {a}  # reads: what the attempt counts for
        assert decision_projects_of_attempt(db, att) == {a, b}  # decisions: everything review can change
        att_id = att.id
    r = login("a@ops.dev").post(f"{API}/ops/attempts/{att_id}/review",
                                json={"outcome": "failed", "final_score": 10, "reason": "Override after a check."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "decision_spans_projects"
    login("ab@ops.dev").ok("POST", f"{API}/ops/attempts/{att_id}/review",
                           json={"outcome": "failed", "final_score": 10, "reason": "Override after a check."})


def _submitted_shared_interview(world):
    admin, ea = world["admin"], world["ea"]
    iv, c1, c2 = _two_projects_sharing_an_interview(admin, world["ida"])
    assign_ops("a@ops.dev", [uuid.UUID(world["A"]["id"]), uuid.UUID(c1["id"])])
    assign_ops("ab@ops.dev", [uuid.UUID(c1["id"]), uuid.UUID(c2["id"])])
    s = ea.ok("POST", f"{API}/me/interview-catalogue/{iv['id']}/start", 201)
    return s, c1, c2


def test_an_interview_decision_needs_projects_whose_step_is_no_longer_pending(world):
    from app.modules.access.resolve import decision_projects_of_session, projects_of_session
    from app.modules.interviews.models import InterviewRequirement, InterviewSession
    from app.modules.projects.models import ProjectMembership

    s, c1, c2 = _submitted_shared_interview(world)
    with SessionLocal() as db:  # Dune's step was already decided some other way (e.g. a lapsed earlier pass)
        req = db.scalar(select(InterviewRequirement).join(ProjectMembership, ProjectMembership.id == InterviewRequirement.membership_id)
                        .where(ProjectMembership.project_id == uuid.UUID(c2["id"])))
        req.status = "satisfied"
        db.commit()
        sess = db.get(InterviewSession, uuid.UUID(s["id"]))
        assert uuid.UUID(c2["id"]) not in projects_of_session(db, sess)
        assert decision_projects_of_session(db, sess) == {uuid.UUID(c1["id"]), uuid.UUID(c2["id"])}


def test_voiding_or_adjusting_a_shared_interview_needs_every_linked_project(world):
    """Void and adjust change the expert's attempt for every project it counts for, like a decision."""
    s, _c1, _c2 = _submitted_shared_interview(world)
    one, both = login("a@ops.dev"), login("ab@ops.dev")
    assert one.get(f"{API}/ops/interviews/{s['id']}").status_code == 200
    r = one.post(f"{API}/ops/interviews/{s['id']}/adjust", json={"extra_minutes": 0, "extend_days": 2, "reason": "Accessibility"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "decision_spans_projects"
    r = one.post(f"{API}/ops/interviews/{s['id']}/void", json={"reason": "Audio failed"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "decision_spans_projects"
    both.ok("POST", f"{API}/ops/interviews/{s['id']}/adjust", json={"extra_minutes": 0, "extend_days": 2, "reason": "Accessibility"})
    assert both.ok("POST", f"{API}/ops/interviews/{s['id']}/void", json={"reason": "Audio failed"})["status"] == "voided"


# --- Interview declarations -----------------------------------------------------------------------------------------

def test_ops_see_only_interview_declarations_of_projects_in_view(world):
    s, c1, c2 = _submitted_shared_interview(world)
    admin = world["admin"]
    _publish_policy(admin, c1["id"], ["client_confidentiality"], ["interviews"])
    _publish_policy(admin, c2["id"], ["client_confidentiality"], ["interviews"])
    assign_ops("a@ops.dev", [uuid.UUID(c1["id"])])
    mine = world["ea"].ok("GET", f"{API}/me/interviews/{s['id']}")["declarations"]
    assert {d["policy_id"] for d in mine} == {f"project:{c1['id']}", f"project:{c2['id']}"}  # the expert sees all
    theirs = login("a@ops.dev").ok("GET", f"{API}/ops/interviews/{s['id']}")["declarations"]
    assert theirs and {d["policy_id"] for d in theirs} == {f"project:{c1['id']}"}
    assert len(admin.ok("GET", f"{API}/ops/interviews/{s['id']}")["declarations"]) == len(mine)


def test_starting_an_interview_accepts_more_declarations_than_one_project_can_have(world):
    """An interview for several projects can require more than 50 declarations; the start request capped them at 50."""
    s, _c1, _c2 = _submitted_shared_interview(world)
    keys = [f"project:{uuid.uuid4()}@1#rule_{i}" for i in range(60)]
    r = world["ea"].post(f"{API}/me/interviews/{s['id']}/start", json={"declarations": keys})
    assert r.status_code == 200, r.text


# --- Staffing compensation snapshot ---------------------------------------------------------------------------------

def _opportunity(ops, email):  # noqa: F811
    from app.modules.workforce.models import StaffingRequest
    from tests.test_workforce import ready_expert

    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": f"Atlas {email}", "capacity": 5})
    e, eid = ready_expert(ops, email, "Snap Shot")  # not a member: the advertised rate applies
    req = request(ops, p, hours=40, advertised_rate=50)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})

    def change_rate(rate):
        with SessionLocal() as db:
            db.get(StaffingRequest, uuid.UUID(req["id"])).advertised_rate = rate
            db.commit()
    return e, req, card(e)["opportunities"][0], change_rate


def test_declining_first_fixes_the_terms_the_expert_was_shown(ops):  # noqa: F811
    e, req, o, change_rate = _opportunity(ops, "decline-first@test.dev")
    change_rate(70)  # before any answer the card shows the live terms
    assert card(e)["opportunities"][0]["rate"] == "70.00"
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "declined"})
    change_rate(99)
    assert card(e)["opportunities"][0]["rate"] == "70.00"  # the declined card still shows what they declined
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 5})
    theirs = ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}/interest")[0]
    assert theirs["rate"] == card(e)["opportunities"][0]["rate"] == "70.00"


def test_the_first_answer_snapshots_terms_even_after_an_unanswered_offer_lapsed(ops):  # noqa: F811
    """An offer made before the expert answered, then expired, leaves the card 'interested' with no answer: the status
    said "answered", so the expert's real first answer kept the terms from when the card was created."""
    from app.modules.projects.models import ProjectMembership
    from app.modules.workforce import staffing

    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = member(ops, p, "lapsed-first@test.dev", "Lapsed First", hours=10, rate=60)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    req = request(ops, p, hours=10)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    assert o["rate"] == "60.00"
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 5, "expires_in_hours": 1})
    clock.set_now(WED + timedelta(hours=2))
    with SessionLocal() as db:
        staffing.expire_offers(db)
        m = db.scalar(select(ProjectMembership).where(ProjectMembership.expert_id == uuid.UUID(eid)))
        next(t for t in reversed(m.terms) if t.accepted_at is not None).rate = 80  # new engagement terms
        db.commit()
    assert card(e)["opportunities"][0]["rate"] == "80.00"  # not answered yet: the live terms
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 5})
    theirs = ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}/interest")[0]
    assert theirs["rate"] == card(e)["opportunities"][0]["rate"] == "80.00"


# --- Acceptance after the request shrank ----------------------------------------------------------------------------

def test_an_offer_cannot_be_accepted_past_a_request_reduced_by_a_new_task_range(ops):  # noqa: F811
    from tests.test_task_based import project

    p = project(ops)  # 10-15 minutes per task
    e, eid = member(ops, p, "shrunk@test.dev", "Shrunk Request", hours=10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 40})
    r = ops.ok("POST", f"{API}/ops/projects/{p['id']}/staffing-requests", 201, json={"week_start": NEXT, "tasks": 40})
    assert r["required_minutes"] == 600
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/offers", 201, json={"expert_id": eid, "hours": 10})
    full = ops.ok("GET", f"{API}/ops/projects/{p['id']}")
    body = {k: full[k] for k in ("name", "description", "capacity", "mandatory_skills", "preferred_skills", "domains",
                                 "min_years_experience", "default_rate", "currency", "weekly_hours")}
    ops.ok("PUT", f"{API}/ops/projects/{p['id']}", json=body | {"pay_basis": "task", "min_minutes_per_task": 5, "max_minutes_per_task": 10})
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{r['id']}")["required_minutes"] == 400
    res = e.post(f"{API}/me/staffing-offers/{offer['id']}/respond", json={"accept": True})
    assert res.status_code == 409 and res.json()["error"]["code"] == "request_filled"
    after = ops.ok("GET", f"{API}/ops/staffing-requests/{r['id']}")
    assert after["accepted_minutes"] == 0 and after["pending_minutes"] == 0 and after["remaining_minutes"] == 400
    assert next(o for o in e.ok("GET", f"{API}/me/staffing-offers") if o["id"] == offer["id"])["status"] == "released"
    # A smaller offer that fits is accepted as usual.
    smaller = ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/offers", 201, json={"expert_id": eid, "hours": 400 / 60})
    e.ok("POST", f"{API}/me/staffing-offers/{smaller['id']}/respond", json={"accept": True})
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{r['id']}")["status"] == "filled"


# --- Withdrawing just after an offer's deadline ---------------------------------------------------------------------

def test_withdrawing_after_the_offer_deadline_before_the_sweep_records_the_withdrawal(ops):  # noqa: F811
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = member(ops, p, "late-withdraw@test.dev", "Late Withdraw", hours=10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    req = request(ops, p, hours=10)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 5})
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201,
                   json={"expert_id": eid, "hours": 5, "expires_in_hours": 1})
    clock.set_now(WED + timedelta(hours=2))  # past the deadline; the sweep hasn't run
    r = e.post(f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "withdrawn"})
    assert r.status_code == 200, r.text
    assert card(e)["opportunities"][0]["status"] == "withdrawn"
    assert next(x for x in e.ok("GET", f"{API}/me/staffing-offers") if x["id"] == offer["id"])["status"] == "expired"
