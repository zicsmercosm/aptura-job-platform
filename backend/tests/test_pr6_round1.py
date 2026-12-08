"""PR 6, CodeRabbit round 1: regressions for the scoped queues, the ops assistant, sourcing, hub downloads, the
dashboard, free-form policy saves, audit scoping and the demo seed."""
import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.access import queues, resolve
from app.modules.access.scope import load_scope
from app.modules.auth.models import User, UserRole
from tests.conftest import Api
from tests.test_hub_assistant import PDF
from tests.test_project_scope import login, world  # noqa: F401  (fixture)
from tests.test_workforce import NEXT

API = "/api/v1"


def _scope(email: str, header: str | None = None):
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == email))
        return load_scope(db, u, header)


def test_sql_scope_predicates_agree_with_the_per_record_resolvers(world):
    """#22, #10, #12: queues filter attempts and interview sessions in SQL, before any limit. The SQL predicates must
    give exactly the per-record answer for every view."""
    from app.modules.assessments.models import AssessmentAttempt
    from app.modules.interviews.models import InterviewSession
    from tests.test_journey import answer_quiz, setup_job

    admin = world["admin"]
    for pid in (world["A"]["id"], world["B"]["id"], None):  # project jobs on A and B, and an evergreen job
        _q, job = setup_job(admin, evergreen=pid is None, project_id=pid)
        for e in (world["ea"], world["eb"], world["e2"]):
            app = e.post(f"{API}/jobs/{job['id']}/apply", json={})
            if app.status_code == 201:
                answer_quiz(e, app.json()["steps"][0]["requirement_id"], correct=False)
    from tests.test_interview_library import publish_interview

    iv = publish_interview(admin, name="Shared screen")
    c = admin.ok("POST", f"{API}/ops/projects", 201, json={"name": "Cobalt", "capacity": 3, "interview_version_ids": [iv["id"]]})
    admin.ok("POST", f"{API}/ops/projects/{c['id']}/invitations", 201, json={"expert_id": world["ida"], "rate": 40})
    for e in (world["ea"], world["eb"]):  # Atlas's member counts for Cobalt's pending requirement; Bee's for nothing
        e.ok("POST", f"{API}/me/interview-catalogue/{iv['id']}/start", 201)
    with SessionLocal() as db:
        attempts = db.scalars(select(AssessmentAttempt)).all()
        sessions = db.scalars(select(InterviewSession)).all()
        assert attempts
        for email, header in [("a@ops.dev", None), ("b@ops.dev", None), ("ab@ops.dev", world["A"]["id"]),
                              ("none@ops.dev", None), ("ops@test.dev", None), ("ops@test.dev", "platform")]:
            sc = _scope(email, header)
            want = {a.id for a in attempts if queues.in_view_any(sc, resolve.projects_of_attempt(db, a))}
            got = set(db.scalars(select(AssessmentAttempt.id).where(resolve.attempt_in_view(sc))))
            assert got == want, (email, header)
            want_s = {s.id for s in sessions if queues.in_view_any(sc, resolve.projects_of_session(db, s))}
            got_s = set(db.scalars(select(InterviewSession.id).where(resolve.session_in_view(sc))))
            assert got_s == want_s, (email, header)


def test_hub_files_download_for_an_ops_account_that_is_also_a_member(world):
    """#9: an ops account with an expert membership on a project it doesn't manage lost its member downloads."""
    admin = world["admin"]
    a = world["A"]
    guide = admin.ok("POST", f"{API}/ops/projects/{a['id']}/hub", 201, json={"kind": "document", "title": "Guide", "body": "Read"})
    admin.ok("POST", f"{API}/ops/hub-resources/{guide['id']}/file", files={"file": ("g.pdf", PDF, "application/pdf")})
    with SessionLocal() as db:  # Member Atlas also gets the ops role, with no project assignments
        u = db.scalar(select(User).where(User.email == "ma@test.dev"))
        u.roles.append(UserRole(role="ops"))
        db.commit()
    ea = Api()
    ea.ok("POST", f"{API}/auth/login", json={"email": "ma@test.dev", "password": "password123"})
    assert ea.get(f"{API}/hub-resources/{guide['id']}/download").content.startswith(b"%PDF")
    assert login("b@ops.dev").get(f"{API}/hub-resources/{guide['id']}/download").status_code == 404


def test_a_large_portfolio_still_gets_a_capacity_answer():
    """#11: 25 projects with long names made the fixture answer longer than OpsAnswer allows."""
    from app.modules.assistant.ops import _fixture

    ctx = {"portfolio": {"note": "Counts only.", "projects": [
        {"project": f"Project {i:02d} " + "x" * 40, "open_staffing_requests": 3, "remaining_minutes": 600} for i in range(40)]},
        "subject": {}, "platform_policies": []}
    out = _fixture(ctx, "what capacity do we need?")
    assert len(out.answer) <= 2000 and "more project(s)" in out.answer and out.answer.endswith("Counts only.")


def test_assistant_subjects_must_belong_to_the_selected_project(world):
    """#13: with Atlas selected, a Borealis proposal form was accepted and its findings mixed with Atlas's context."""
    from tests.test_compliance_integrity import FORM

    admin = world["admin"]
    f = admin.ok("POST", f"{API}/ops/projects/{world['B']['id']}/proposal-forms", 201, json=FORM)
    ab = login("ab@ops.dev", world["A"]["id"])
    r = ab.post(f"{API}/ops/assistant", json={"message": "Is this form OK?", "subject_type": "proposal_form", "subject_id": f["id"]})
    assert r.status_code == 404
    ok = login("ab@ops.dev", world["B"]["id"]).ok("POST", f"{API}/ops/assistant",
                                                    json={"message": "Is this form OK?", "subject_type": "proposal_form", "subject_id": f["id"]})
    assert ok["project"] == "Borealis"


def test_general_campaign_visits_count_in_the_all_projects_funnel(world):
    """#14: visits to a campaign link with no job were dropped from the overview funnel even for admins."""
    admin = world["admin"]
    link = admin.ok("POST", f"{API}/ops/campaign-links", 201, json={"channel": "inbound", "label": "Newsletter"})
    Api().ok("GET", f"{API}/links/{link['code']}", headers={"X-Visitor-Id": "visitor-9999"})
    assert admin.ok("GET", f"{API}/ops/sourcing")["funnel"]["channels"]["inbound"]["visits"] == 1
    assert login("a@ops.dev").ok("GET", f"{API}/ops/sourcing")["funnel"]["channels"]["inbound"]["visits"] == 0


def test_pending_interviews_appear_in_the_qualification_summary(world):
    """#15: a membership whose only requirement is an interview showed "none" in the assistant's summary."""
    from app.modules.assistant import ops_context
    from app.modules.interviews.models import InterviewRequirement
    from app.modules.projects.models import ProjectMembership

    from tests.test_interview_library import publish_interview

    admin = world["admin"]
    iv = publish_interview(admin, name="Only an interview")
    c = admin.ok("POST", f"{API}/ops/projects", 201, json={"name": "Cobalt", "capacity": 3, "interview_version_ids": [iv["id"]]})
    admin.ok("POST", f"{API}/ops/projects/{c['id']}/invitations", 201, json={"expert_id": world["ida"], "rate": 40})
    with SessionLocal() as db:
        assert db.scalar(select(InterviewRequirement.id).join(ProjectMembership, ProjectMembership.id == InterviewRequirement.membership_id)
                         .where(ProjectMembership.project_id == uuid.UUID(c["id"])))
        ctx = ops_context.project_context(db, uuid.UUID(c["id"]))
    assert ctx["qualification_requirements_by_status"].get("pending", 0) >= 1


def test_expert_ops_accounts_keep_their_invitations_to_private_jobs(world):
    """#16: an expert+ops account invited to a private job outside its projects got 404 on the job."""
    from tests.test_sourcing import job

    admin = world["admin"]
    private = job(admin, "Private role", visibility="invite_only")
    admin.ok("POST", f"{API}/ops/jobs/{private['id']}/invitations", 201, json={"expert_ids": [world["ida"]]})
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == "ma@test.dev"))
        u.roles.append(UserRole(role="ops"))
        db.commit()
    ea = Api()
    ea.ok("POST", f"{API}/auth/login", json={"email": "ma@test.dev", "password": "password123"})
    assert ea.ok("GET", f"{API}/jobs/{private['id']}")["title"] == "Private role"
    assert login("a@ops.dev").get(f"{API}/jobs/{private['id']}").status_code == 404


def test_dashboard_resolves_visible_experts_once_per_week(world, monkeypatch):
    """#17: the dashboard recomputed the visible expert set for every pending availability review."""
    from app.modules.workforce import router as wr
    from app.modules.workforce.models import WeeklyAvailability

    with SessionLocal() as db:
        wk = __import__("datetime").date.fromisoformat(NEXT)
        for e in (world["ida"], world["id2"], world["idb"]):
            row = db.scalar(select(WeeklyAvailability).where(WeeklyAvailability.expert_id == uuid.UUID(e),
                                                             WeeklyAvailability.week_start == wk))
            if row is None:
                row = WeeklyAvailability(expert_id=uuid.UUID(e), week_start=wk, declared_minutes=600)
                db.add(row)
            row.review_status = "needs_review"
        db.commit()
    calls = []
    real = wr._experts_in_view
    monkeypatch.setattr(wr, "_experts_in_view", lambda *a: calls.append(a[2]) or real(*a))
    login("a@ops.dev").ok("GET", f"{API}/ops/dashboard")
    assert len(calls) == 1


def test_free_form_saves_keep_the_workflows_and_templates(world):
    """#27: a free-form save reset the version's workflows to all five and dropped its template lineage."""
    from app.modules.compliance.models import ProjectPolicy

    admin = world["admin"]
    a = world["A"]
    ws = admin.ok("GET", f"{API}/ops/projects/{a['id']}/compliance")
    tid = next(t["id"] for t in ws["templates"] if t["key"] == "no_ai_written_briefs")
    d = admin.ok("PUT", f"{API}/ops/projects/{a['id']}/compliance/draft", json={"template_ids": [tid], "applies_to": ["proposals"]})
    admin.ok("POST", f"{API}/ops/projects/{a['id']}/compliance/draft/{d['id']}/publish", 201, json={"revision": d["preview"]["revision"]})
    v2 = admin.ok("POST", f"{API}/ops/projects/{a['id']}/policy", 201, json={"rules": {"ai_written_briefs_prohibited": True,
                                                                                      "assistant_examples_prohibited": True}})
    assert v2["applies_to"] == ["proposals"]
    with SessionLocal() as db:
        pp = db.scalar(select(ProjectPolicy).where(ProjectPolicy.project_id == uuid.UUID(a["id"]), ProjectPolicy.version == 2))
        assert [str(x) for x in pp.template_ids] == [tid]
    v3 = admin.ok("POST", f"{API}/ops/projects/{a['id']}/policy", 201, json={"rules": {}, "applies_to": ["onboarding"]})
    assert v3["applies_to"] == ["onboarding"]


def test_support_request_audit_events_carry_their_project(world):
    """#1: support-request events fell through to platform-level and left the project's expert timeline."""
    from app.modules.audit.models import AuditEvent

    eb = world["eb"]
    eb.ok("POST", f"{API}/me/support-requests", 201,
          json={"category": "project", "message": "Question about Borealis tasks", "context": {"project_id": world["B"]["id"]}})
    with SessionLocal() as db:
        pids = set(db.scalars(select(AuditEvent.project_id).where(AuditEvent.entity_type == "support_request")))
    assert pids == {uuid.UUID(world["B"]["id"])}
    rec = login("b@ops.dev").ok("GET", f"{API}/ops/experts/{world['idb']}")
    assert any(ev["entity_type"] == "support_request" for ev in rec["timeline"])


def test_an_interrupted_seed_reuses_its_staffing_request(world):
    """#4: rerunning the seed after an interruption created a second demo request (and cards and notifications)."""
    from seed.scoped import _existing_request

    admin = world["admin"]
    a = world["A"]
    assert _existing_request(a["id"], "Python code-evaluation sprint", NEXT) is None
    req = admin.ok("POST", f"{API}/ops/projects/{a['id']}/staffing-requests", 201, json={
        "week_start": NEXT, "mode": "incremental", "hours": 40, "opportunity_title": "Python code-evaluation sprint"})
    assert _existing_request(a["id"], "Python code-evaluation sprint", NEXT) == {"id": req["id"]}


# --- #39-#42: shared qualifications and library permissions -----------------------------------------------------

def test_an_attempt_does_not_open_to_a_project_whose_requirement_another_attempt_satisfied(world):
    """#39: an older failed attempt mapped to a project whose requirement a later attempt had already satisfied."""
    from app.modules.assessments.models import AssessmentAttempt
    from tests.test_journey import answer_quiz, setup_job

    admin = world["admin"]
    quiz, ev = setup_job(admin)  # evergreen job: the first (failed) attempt belongs to no project
    app = world["eb"].ok("POST", f"{API}/jobs/{ev['id']}/apply", 201, json={})
    answer_quiz(world["eb"], app["steps"][0]["requirement_id"], correct=False)
    jb = admin.ok("POST", f"{API}/ops/jobs", 201, json={"job_type": "project", "project_id": world["A"]["id"], "title": "Atlas Python",
                                                         "summary": "x", "skills": ["Python"], "assessment_version_ids": [quiz["latest"]["id"]]})
    admin.ok("POST", f"{API}/ops/jobs/{jb['id']}/publish")
    app2 = world["eb"].ok("POST", f"{API}/jobs/{jb['id']}/apply", 201, json={})
    step = app2["steps"][0]
    if step["status"] != "satisfied":
        answer_quiz(world["eb"], step["requirement_id"], correct=True)
    with SessionLocal() as db:
        first = db.scalar(select(AssessmentAttempt).where(AssessmentAttempt.status == "failed"))
        assert uuid.UUID(world["A"]["id"]) not in resolve.projects_of_attempt(db, first)
    assert login("a@ops.dev").get(f"{API}/ops/attempts/{first.id}").status_code == 404


def test_a_catalogue_interview_counts_for_the_project_that_requires_it_before_it_is_decided(world):
    """#40: a session started from the catalogue had no project until decided, so the project's ops couldn't see it."""
    from tests.test_interview_library import publish_interview

    admin = world["admin"]
    iv = publish_interview(admin, name="Atlas screen")
    c = admin.ok("POST", f"{API}/ops/projects", 201, json={"name": "Cobalt", "capacity": 3, "interview_version_ids": [iv["id"]]})
    make = __import__("tests.test_project_scope", fromlist=["make_ops"]).make_ops
    make("c@ops.dev", "Ops C")
    from tests.conftest import assign_ops

    assign_ops("c@ops.dev", [uuid.UUID(c["id"])])
    admin.ok("POST", f"{API}/ops/projects/{c['id']}/invitations", 201, json={"expert_id": world["ida"], "rate": 40})
    s = world["ea"].ok("POST", f"{API}/me/interview-catalogue/{iv['id']}/start", 201)
    oc = login("c@ops.dev")
    assert oc.get(f"{API}/ops/interviews/{s['id']}").status_code == 200
    assert s["id"] in {x["id"] for x in oc.ok("GET", f"{API}/ops/interviews")}
    assert login("b@ops.dev").get(f"{API}/ops/interviews/{s['id']}").status_code == 404


def test_generating_from_a_brief_needs_access_to_that_project_or_job(world):
    """#41: library.manage let a user generate from any project's brief by id."""
    from tests.conftest import assign_ops

    assign_ops("a@ops.dev", [uuid.UUID(world["A"]["id"])], permissions=("library.manage",))
    ops_a = login("a@ops.dev")
    body = {"name": "Generated check", "skills": ["Python"], "question_count": 3}
    assert ops_a.post(f"{API}/ops/assessments/generate", json={**body, "project_id": world["B"]["id"]}).status_code == 404
    assert ops_a.post(f"{API}/ops/assessments/generate", json={**body, "project_id": world["A"]["id"]}).status_code == 201
    assert ops_a.post(f"{API}/ops/assessments/generate", json=body).status_code == 201  # text-only still works


def test_granting_an_attempt_leaves_other_projects_applications_alone(world):
    """#42: granting an attempt reopened rejected applications in projects the caller doesn't manage."""
    from tests.test_journey import QUIZ, answer_quiz

    admin = world["admin"]
    quiz = admin.ok("POST", f"{API}/ops/assessments", 201, json={**QUIZ, "version": {**QUIZ["version"], "max_attempts": 1}})
    apps = {}
    for key in ("A", "B"):
        j = admin.ok("POST", f"{API}/ops/jobs", 201, json={"job_type": "project", "project_id": world[key]["id"], "title": f"{key} quiz",
                                                            "summary": "x", "skills": ["Python"], "assessment_version_ids": [quiz["latest"]["id"]]})
        admin.ok("POST", f"{API}/ops/jobs/{j['id']}/publish")
        apps[key] = world["e2"].ok("POST", f"{API}/jobs/{j['id']}/apply", 201, json={})
    answer_quiz(world["e2"], apps["A"]["steps"][0]["requirement_id"], correct=False)
    statuses = {k: world["e2"].ok("GET", f"{API}/me/applications/{a['id']}")["status"] for k, a in apps.items()}
    assert statuses == {"A": "rejected", "B": "rejected"}
    login("a@ops.dev").ok("POST", f"{API}/ops/experts/{world['id2']}/assessment-versions/{quiz['latest']['id']}/grant-attempt", 201,
                          json={"reason": "Connection dropped during the first attempt"})
    after = {k: world["e2"].ok("GET", f"{API}/me/applications/{a['id']}")["status"] for k, a in apps.items()}
    assert after == {"A": "assessing", "B": "rejected"}
