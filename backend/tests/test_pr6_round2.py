"""PR 6, CodeRabbit round 2: regressions for interview declarations, decisions that span projects, the assistant's
attempt context, policy declaration limits, staffing compensation and offers, task-range changes and the demo seed."""
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.modules.compliance.models import SubmissionDeclaration
from tests.test_interview_library import publish_interview
from tests.test_project_scope import assign_ops, login, world  # noqa: F401  (fixture)
from tests.test_staffing_interest import _publish_policy, card, member, request
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)
from tests.test_workforce import NEXT, WED

API = "/api/v1"


def _two_projects_sharing_an_interview(admin, ida):
    """Two projects that use the same interview; the expert is invited to both, so one session counts for both."""
    iv = publish_interview(admin, name="Shared screen")
    c1 = admin.ok("POST", f"{API}/ops/projects", 201, json={"name": "Cobalt", "capacity": 3, "interview_version_ids": [iv["id"]]})
    c2 = admin.ok("POST", f"{API}/ops/projects", 201, json={"name": "Dune", "capacity": 3, "interview_version_ids": [iv["id"]]})
    for c in (c1, c2):
        admin.ok("POST", f"{API}/ops/projects/{c['id']}/invitations", 201, json={"expert_id": ida, "rate": 40})
    return iv, c1, c2


# --- Interview declarations -----------------------------------------------------------------------------------------

def test_an_interview_policy_asks_for_its_declarations_before_the_interview_starts(world):
    """A project policy that applies to interviews had no path that required its declarations."""
    admin, ea = world["admin"], world["ea"]
    iv, c1, _c2 = _two_projects_sharing_an_interview(admin, world["ida"])
    _publish_policy(admin, c1["id"], ["client_confidentiality"], ["interviews"])
    s = ea.ok("POST", f"{API}/me/interview-catalogue/{iv['id']}/start", 201)
    view = ea.ok("GET", f"{API}/me/interviews/{s['id']}")
    keys = [d["key"] for d in view["declarations"]]
    assert keys and all(k.startswith(f"project:{c1['id']}") for k in keys) and not any(d["declared"] for d in view["declarations"])
    r = ea.post(f"{API}/me/interviews/{s['id']}/start", json={})
    assert r.status_code in (409, 422) and {f["code"] for f in r.json()["error"]["findings"]} == {"declaration_required"}
    assert ea.ok("GET", f"{API}/me/interviews/{s['id']}")["status"] == "invited"
    started = ea.ok("POST", f"{API}/me/interviews/{s['id']}/start", json={"declarations": keys})
    assert started["status"] == "in_progress" and all(d["declared"] for d in started["declarations"])
    with SessionLocal() as db:
        made = db.scalars(select(SubmissionDeclaration.declaration_id).where(
            SubmissionDeclaration.subject_type == "interview", SubmissionDeclaration.subject_id == uuid.UUID(s["id"]))).all()
    assert made


def test_interviews_without_an_interview_policy_start_as_before(world):
    admin, ea = world["admin"], world["ea"]
    iv, c1, _c2 = _two_projects_sharing_an_interview(admin, world["ida"])
    _publish_policy(admin, c1["id"], ["client_confidentiality"], ["onboarding"])  # doesn't cover interviews
    s = ea.ok("POST", f"{API}/me/interview-catalogue/{iv['id']}/start", 201)
    assert ea.ok("GET", f"{API}/me/interviews/{s['id']}")["declarations"] == []
    assert ea.ok("POST", f"{API}/me/interviews/{s['id']}/start")["status"] == "in_progress"


# --- Decisions that span projects -----------------------------------------------------------------------------------

def test_ops_of_one_project_cannot_decide_an_interview_that_also_counts_for_another(world):
    """Architecture finding: a decision applied to every linked project, but ops only needed access to one."""
    admin, ea = world["admin"], world["ea"]
    iv, c1, c2 = _two_projects_sharing_an_interview(admin, world["ida"])
    assign_ops("a@ops.dev", [uuid.UUID(world["A"]["id"]), uuid.UUID(c1["id"])])
    assign_ops("ab@ops.dev", [uuid.UUID(c1["id"]), uuid.UUID(c2["id"])])
    s = ea.ok("POST", f"{API}/me/interview-catalogue/{iv['id']}/start", 201)
    ea.ok("POST", f"{API}/me/interviews/{s['id']}/start")
    ea.ok("PUT", f"{API}/me/interviews/{s['id']}/answers/q1", json={"text": "Exponential backoff with jitter and a DLQ."})
    ea.ok("POST", f"{API}/me/interviews/{s['id']}/submit")
    one = login("a@ops.dev")
    assert one.get(f"{API}/ops/interviews/{s['id']}").status_code == 200  # can still read it
    r = one.post(f"{API}/ops/interviews/{s['id']}/decide", json={"outcome": "passed", "reason": "Clear, correct design."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "decision_spans_projects"
    both = login("ab@ops.dev")
    both.ok("POST", f"{API}/ops/interviews/{s['id']}/decide", json={"outcome": "passed", "reason": "Clear, correct design."})


def test_check_decide_rules():
    from types import SimpleNamespace

    from app.core.errors import DomainError
    from app.modules.access.resolve import check_decide

    a, b = uuid.uuid4(), uuid.uuid4()

    def sc(assigned, admin=False, perms=()):
        return SimpleNamespace(is_admin=admin, permissions=set(perms), can_access=lambda p: admin or p in assigned)

    check_decide(sc({a, b}), {a, b}, "talent.manage", "Attempt")
    check_decide(sc(set(), perms=["talent.manage"]), {a, b, None}, "talent.manage", "Attempt")
    check_decide(sc(set(), admin=True), {a, None}, "talent.manage", "Attempt")
    for scope, projects in ((sc({a}), {a, b}), (sc({a}), {a, None})):
        try:
            check_decide(scope, projects, "talent.manage", "Attempt")
        except DomainError as e:
            assert e.code == "decision_spans_projects"
        else:
            raise AssertionError("expected a 409")


# --- The assistant's attempt context --------------------------------------------------------------------------------

def test_the_assistant_gets_only_declarations_of_projects_in_view(world, monkeypatch):
    """An attempt that counts for A and B sent B's declaration text to the model for an operator who sees only A."""
    from app.modules.access.scope import load_scope
    from app.modules.assessments import service as assessments
    from app.modules.assessments.models import AssessmentAttempt
    from app.modules.assistant.ops import _subject_context
    from app.modules.auth.models import User
    from app.modules.compliance.policy import Declaration
    from tests.test_journey import answer_quiz, setup_job

    _q, job = setup_job(world["admin"], evergreen=False, project_id=world["A"]["id"])
    app = world["e2"].ok("POST", f"{API}/jobs/{job['id']}/apply", 201, json={})
    answer_quiz(world["e2"], app["steps"][0]["requirement_id"], correct=True)
    a_id, b_id = world["A"]["id"], world["B"]["id"]
    decls = [Declaration("a_rule", f"project:{a_id}", "1", "Atlas-only rule text"),
             Declaration("b_rule", f"project:{b_id}", "1", "Borealis secret rule text"),
             Declaration("tools", "assessment:x", "1", "Permitted tools")]
    monkeypatch.setattr(assessments, "required_declarations", lambda db, a: decls)
    with SessionLocal() as db:
        att = db.scalar(select(AssessmentAttempt).where(AssessmentAttempt.expert_id == uuid.UUID(world["id2"])))
        u = db.scalar(select(User).where(User.email == "a@ops.dev"))
        ctx = _subject_context(db, "attempt", att.id, load_scope(db, u, None))
        admin = db.scalar(select(User).where(User.email == "admin@test.dev"))
        full = _subject_context(db, "attempt", att.id, load_scope(db, admin, None))
    texts = [d["text"] for d in ctx["declarations"]]
    assert "Borealis secret rule text" not in str(ctx) and texts == ["Atlas-only rule text", "Permitted tools"]
    assert ctx["other_project_declarations"] == 1
    assert len(full["declarations"]) == 3 and full["other_project_declarations"] == 0


# --- Policy declaration limits --------------------------------------------------------------------------------------

def test_project_policies_save_with_as_many_declarations_as_templates_can_compose(world):
    """The editor sent back up to 20 composed declarations; the save and the dry run accepted five."""
    admin, a = world["admin"], world["A"]
    decls = [{"id": f"rule_{i}", "text": f"I confirm project rule number {i} applies to my work."} for i in range(12)]
    admin.ok("POST", f"{API}/ops/projects/{a['id']}/policy", json={"rules": {}, "declarations": decls, "notes": "Notes only"})
    r = admin.post(f"{API}/ops/compliance/check", json={"level": "project", "project_id": a["id"], "declarations": decls})
    assert r.status_code == 200
    too_many = decls + [{"id": f"x_{i}", "text": f"I confirm extra project rule {i} applies."} for i in range(9)]
    assert admin.post(f"{API}/ops/projects/{a['id']}/policy", json={"declarations": too_many}).status_code == 422


# --- Staffing compensation, offers and declarations ----------------------------------------------------------------

def test_an_hours_update_keeps_the_rate_the_expert_answered_with(ops):  # noqa: F811
    from app.modules.workforce.models import StaffingRequest

    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    from tests.test_workforce import ready_expert

    e, eid = ready_expert(ops, "keep@test.dev", "Keep Rate")  # not a member: the advertised rate applies
    req = request(ops, p, hours=40, advertised_rate=50)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    first = o["rate"]
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 10})
    with SessionLocal() as db:  # terms change after the answer (here: the advertised rate)
        db.get(StaffingRequest, uuid.UUID(req["id"])).advertised_rate = 99
        db.commit()
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 8})
    theirs = ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}/interest")[0]
    mine = card(e)["opportunities"][0]
    assert first == "50.00" and theirs["rate"] == mine["rate"] == first and theirs["rate_basis"] == mine["rate_basis"]
    assert theirs["interested_minutes"] == 480


def test_a_replacement_offer_after_a_lapsed_deadline_takes_over_the_interest(ops):  # noqa: F811
    """Architecture finding: an offer issued after the first offer's deadline (before the sweep) wasn't linked."""
    from app.modules.workforce import staffing

    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = member(ops, p, "relink@test.dev", "Relink Person", hours=10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    req = request(ops, p, hours=10)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 5})
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 5, "expires_in_hours": 1})
    clock.set_now(WED + timedelta(hours=2))  # the first offer's deadline passed; the sweep hasn't run
    second = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 5})
    e.ok("POST", f"{API}/me/staffing-offers/{second['id']}/respond", json={"accept": True})
    with SessionLocal() as db:
        staffing.expire_offers(db)
        db.commit()
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}/interest")[0]["status"] == "accepted"
    assert card(e)["opportunities"][0]["status"] == "accepted"


def test_a_refused_acceptance_does_not_record_the_declarations_it_carried(ops):  # noqa: F811
    """Architecture finding: a released offer still stored the declarations ticked with it, so later offers skipped them."""
    from app.modules.integrity.models import SubmissionSignal

    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = member(ops, p, "refused@test.dev", "Refused Person", hours=10)
    _publish_policy(ops, p["id"], ["client_confidentiality"], ["staffing"])
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    req = request(ops, p, hours=10)
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201,
                   json={"expert_id": eid, "hours": 5, "review_reason": "No findings", "reviewed_violation_ids": []})
    keys = [d["key"] for d in next(o for o in e.ok("GET", f"{API}/me/staffing-offers") if o["id"] == offer["id"])["declarations"]]
    with SessionLocal() as db:  # a violation confirmed after the offer
        db.add(SubmissionSignal(subject_type="attempt", subject_id=uuid.UUID(eid), expert_id=uuid.UUID(eid), kind="duplicate_file",
                                source="rule", summary="test", details={}, status="confirmed_violation"))
        db.commit()
    r = e.post(f"{API}/me/staffing-offers/{offer['id']}/respond", json={"accept": True, "declarations": keys})
    assert r.status_code == 409
    mid = next(x["id"] for x in e.ok("GET", f"{API}/me/projects") if x["project_id"] == p["id"])
    listed = e.ok("GET", f"{API}/me/memberships/{mid}/declarations")
    assert any(not d["declared"] for d in listed if d["key"] in keys)


# --- Task-range changes ---------------------------------------------------------------------------------------------

def test_a_new_task_range_retargets_open_requests_given_in_tasks(ops):  # noqa: F811
    from tests.test_task_based import project

    p = project(ops)
    r = ops.ok("POST", f"{API}/ops/projects/{p['id']}/staffing-requests", 201, json={"week_start": NEXT, "tasks": 400})
    assert r["required_minutes"] == 6000
    full = ops.ok("GET", f"{API}/ops/projects/{p['id']}")
    body = {k: full[k] for k in ("name", "description", "capacity", "mandatory_skills", "preferred_skills", "domains",
                                 "min_years_experience", "default_rate", "currency", "weekly_hours")}
    ops.ok("PUT", f"{API}/ops/projects/{p['id']}", json=body | {"pay_basis": "task", "min_minutes_per_task": 30, "max_minutes_per_task": 60})
    after = ops.ok("GET", f"{API}/ops/staffing-requests/{r['id']}")
    # 400 tasks at the new slowest pace: 400 x 60 = 24,000 minutes, and the remaining tasks read on the same range.
    assert after["required_tasks"] == 400 and after["required_minutes"] == 24000
    assert after["task_minutes"] == {"min": 30, "max": 60} and after["remaining_tasks"]["min"] == 400


# --- Demo seed --------------------------------------------------------------------------------------------------

def test_the_seed_reuses_only_a_same_week_request_that_still_takes_responses(world):
    from seed.scoped import _existing_request

    admin, a = world["admin"], world["A"]
    req = admin.ok("POST", f"{API}/ops/projects/{a['id']}/staffing-requests", 201, json={
        "week_start": NEXT, "mode": "incremental", "hours": 40, "opportunity_title": "Python code-evaluation sprint"})
    assert _existing_request(a["id"], "Python code-evaluation sprint", NEXT) == {"id": req["id"]}
    later = (clock.now().date() + timedelta(days=14)).isoformat()
    assert _existing_request(a["id"], "Python code-evaluation sprint", later) is None
    admin.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/status", json={"status": "closed"})
    assert _existing_request(a["id"], "Python code-evaluation sprint", NEXT) is None
