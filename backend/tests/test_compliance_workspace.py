"""PR 6: project compliance workspace. Platform safeguards are locked, ordinary ops configure approved templates for
their own projects only, custom wording needs a second person's approval, and publishing never rewrites history."""
import uuid

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.modules.audit.models import AuditEvent
from tests.conftest import Api, accept_invitation, admin_api, assign_ops
from tests.test_project_scope import login, make_ops
from tests.test_workforce import WED, ready_expert

API = "/api/v1"


@pytest.fixture
def setup():
    clock.set_now(WED)
    admin = admin_api()
    a = admin.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5, "mandatory_skills": ["Clinical medicine"]})
    b = admin.ok("POST", f"{API}/ops/projects", 201, json={"name": "Borealis", "capacity": 5})
    make_ops("a@ops.dev", "Ops A")
    make_ops("b@ops.dev", "Ops B")
    make_ops("owner@ops.dev", "Compliance Owner")
    assign_ops("a@ops.dev", [uuid.UUID(a["id"])])
    assign_ops("b@ops.dev", [uuid.UUID(b["id"])])
    assign_ops("owner@ops.dev", [], permissions=("compliance.manage",))
    yield {"admin": admin, "A": a, "B": b}
    clock.set_now(None)


def tid(ws, key):
    return next(t["id"] for t in ws["templates"] if t["key"] == key)


def test_workspace_shows_locked_safeguards_templates_and_recommendations(setup):
    ops_a = login("a@ops.dev")
    ws = ops_a.ok("GET", f"{API}/ops/projects/{setup['A']['id']}/compliance")
    assert ws["platform"] and all(p["locked"] for p in ws["platform"])
    assert not ws["can_manage_templates"]
    keys = {t["key"] for t in ws["templates"]}
    assert {"no_ai_written_briefs", "client_confidentiality", "clinical_judgement"} <= keys
    assert next(t for t in ws["templates"] if t["key"] == "clinical_judgement")["recommended"]
    assert any("Clinical judgement" in m for m in ws["missing"])
    assert ws["current"] is None and ws["draft"] is None
    # Another project's workspace is out of reach.
    assert ops_a.get(f"{API}/ops/projects/{setup['B']['id']}/compliance").status_code == 404


def test_project_ops_publish_from_approved_templates_with_impact_and_history(setup):
    a = setup["A"]
    admin = setup["admin"]
    e, eid = ready_expert(admin, "m@test.dev", "Member")
    m = admin.ok("POST", f"{API}/ops/projects/{a['id']}/invitations", 201, json={"expert_id": eid, "rate": 40, "weekly_hours": 10})
    accept_invitation(e, m["id"])  # declared against the platform confidentiality only (no project policy yet)
    ops_a = login("a@ops.dev")
    ws = ops_a.ok("GET", f"{API}/ops/projects/{a['id']}/compliance")
    d = ops_a.ok("PUT", f"{API}/ops/projects/{a['id']}/compliance/draft",
                 json={"template_ids": [tid(ws, "client_confidentiality"), tid(ws, "no_ai_written_briefs")],
                       "applies_to": ["onboarding", "proposals"], "notes": "Client asked for confidentiality"})
    pv = d["preview"]
    assert pv["check"]["outcome"] == "allowed"
    assert pv["rules"] == {"ai_written_briefs_prohibited": True}
    assert pv["impact"]["next_version"] == 1 and pv["impact"]["active_memberships"] == 1 and pv["impact"]["reacknowledge"]
    assert "client_confidentiality" in pv["impact"]["new_or_changed_declarations"]
    assert any("client's name" in t for t in pv["expert_preview"]["declarations"])
    # The draft is not binding until published.
    assert len(ops_a.ok("GET", f"{API}/ops/projects/{a['id']}/policy")["declarations"]) == 1
    pp = ops_a.ok("POST", f"{API}/ops/projects/{a['id']}/compliance/draft/{d['id']}/publish", 201)
    assert pp["version"] == 1 and pp["applies_to"] == ["onboarding", "proposals"]
    pol = ops_a.ok("GET", f"{API}/ops/projects/{a['id']}/policy")
    assert {x["id"] for x in pol["declarations"]} == {"confidentiality", "client_confidentiality"}
    # Publishing again from a closed draft is refused; history keeps every version with its acknowledgements.
    assert ops_a.post(f"{API}/ops/projects/{a['id']}/compliance/draft/{d['id']}/publish").status_code == 409
    d2 = ops_a.ok("PUT", f"{API}/ops/projects/{a['id']}/compliance/draft",
                  json={"template_ids": [tid(ws, "client_confidentiality")], "applies_to": ["onboarding"]})
    assert d2["preview"]["impact"]["removed_declarations"] == [] and d2["preview"]["impact"]["next_version"] == 2
    ops_a.ok("POST", f"{API}/ops/projects/{a['id']}/compliance/draft/{d2['id']}/publish", 201)
    ws2 = ops_a.ok("GET", f"{API}/ops/projects/{a['id']}/compliance")
    assert [h["version"] for h in ws2["history"]] == [2, 1]
    assert ws2["history"][1]["rules"] == {"ai_written_briefs_prohibited": True}  # v1 unchanged
    with SessionLocal() as db:
        acts = [ev.action for ev in db.scalars(select(AuditEvent).where(AuditEvent.project_id == uuid.UUID(a["id"]),
                                                                        AuditEvent.action == "project_policy_published"))]
    assert len(acts) == 2


def test_policy_applies_only_to_the_workflows_it_names(setup):
    a = setup["A"]
    ops_a = login("a@ops.dev")
    ws = ops_a.ok("GET", f"{API}/ops/projects/{a['id']}/compliance")
    d = ops_a.ok("PUT", f"{API}/ops/projects/{a['id']}/compliance/draft",
                 json={"template_ids": [tid(ws, "client_confidentiality")], "applies_to": ["proposals"]})
    ops_a.ok("POST", f"{API}/ops/projects/{a['id']}/compliance/draft/{d['id']}/publish", 201)
    # Not "onboarding": joining the project asks for the platform confidentiality declaration only.
    admin = setup["admin"]
    e, eid = ready_expert(admin, "j@test.dev", "Joiner")
    m = admin.ok("POST", f"{API}/ops/projects/{a['id']}/invitations", 201, json={"expert_id": eid, "rate": 40, "weekly_hours": 10})
    assert [x["id"] for x in e.ok("GET", f"{API}/me/memberships/{m['id']}/declarations")] == ["confidentiality"]


def test_ordinary_ops_cant_change_platform_rules_or_use_unapproved_options(setup):
    a, b = setup["A"], setup["B"]
    ops_a = login("a@ops.dev")
    # The free-form editor is for compliance owners.
    r = ops_a.post(f"{API}/ops/projects/{a['id']}/policy", json={"rules": {"ai_written_briefs_prohibited": True}})
    assert r.status_code == 403
    # Templates: create/approve need compliance.manage.
    body = {"key": "rogue", "title": "Rogue", "summary": "Switches things off", "rules": {"independent_work": False},
            "applies_to": ["assessments"]}
    assert ops_a.post(f"{API}/ops/compliance/templates", json=body).status_code == 403
    # A draft can only use approved templates available to the project.
    owner = login("owner@ops.dev")
    t = owner.ok("POST", f"{API}/ops/compliance/templates", 201, json={**body, "rules": {"assistant_examples_prohibited": True}})
    r = ops_a.put(f"{API}/ops/projects/{a['id']}/compliance/draft", json={"template_ids": [t["id"]], "applies_to": ["assessments"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "template_not_available"
    # Weakening a platform safeguard is blocked at every tier, even for compliance owners.
    r = owner.post(f"{API}/ops/compliance/templates", json=body)
    assert r.status_code == 409 and r.json()["error"]["findings"][0]["code"] == "weakens_mandatory_policy"
    r = ops_a.post(f"{API}/ops/projects/{a['id']}/compliance/requests",
                   json={"title": "Relax", "rationale": "Please allow help from colleagues", "rules": {"independent_work": False},
                         "applies_to": ["assessments"]})
    assert r.status_code == 409
    # A's ops can't touch B.
    assert ops_a.put(f"{API}/ops/projects/{b['id']}/compliance/draft", json={"template_ids": [], "applies_to": ["proposals"]}).status_code == 404
    assert ops_a.get(f"{API}/ops/compliance/review").status_code == 403


def test_template_approval_needs_a_second_person(setup):
    owner = login("owner@ops.dev")
    t = owner.ok("POST", f"{API}/ops/compliance/templates", 201,
                 json={"key": "export_control", "title": "Export control", "summary": "No export-controlled data in tasks.",
                       "declarations": [{"id": "export_control", "text": "I will not share export-controlled technical data."}],
                       "applies_to": ["onboarding"]})
    r = owner.post(f"{API}/ops/compliance/templates/{t['id']}/status", json={"status": "approved"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "second_person_required"
    ok = setup["admin"].ok("POST", f"{API}/ops/compliance/templates/{t['id']}/status", json={"status": "approved"})
    assert ok["status"] == "approved"
    # A new version of the same key retires the old one only once approved.
    t2 = owner.ok("POST", f"{API}/ops/compliance/templates", 201,
                  json={"key": "export_control", "title": "Export control", "summary": "No export-controlled data at all.",
                        "declarations": [{"id": "export_control", "text": "I will not share any export-controlled data."}],
                        "applies_to": ["onboarding"]})
    assert t2["version"] == 2 and t2["status"] == "draft"
    setup["admin"].ok("POST", f"{API}/ops/compliance/templates/{t2['id']}/status", json={"status": "approved"})
    q = owner.ok("GET", f"{API}/ops/compliance/review")["templates"]
    assert {(x["version"], x["status"]) for x in q if x["key"] == "export_control"} == {(1, "retired"), (2, "approved")}


def test_custom_requests_including_ai_drafts_need_review_before_use(setup):
    a = setup["A"]
    ops_a = login("a@ops.dev")
    req = ops_a.ok("POST", f"{API}/ops/projects/{a['id']}/compliance/requests", 201,
                   json={"title": "Trial site confidentiality", "rationale": "The sponsor requires a site-specific statement.",
                         "declarations": [{"id": "trial_site", "text": "I will not identify trial sites or investigators."}],
                         "applies_to": ["onboarding"], "ai_drafted": True})
    assert req["status"] == "pending" and req["ai_drafted"]
    ws = ops_a.ok("GET", f"{API}/ops/projects/{a['id']}/compliance")
    assert all(t["title"] != "Trial site confidentiality" for t in ws["templates"])  # not usable yet
    owner = login("owner@ops.dev")
    assert [r["id"] for r in owner.ok("GET", f"{API}/ops/compliance/review")["requests"]] == [req["id"]]
    done = owner.ok("POST", f"{API}/ops/compliance/requests/{req['id']}/review", json={"approve": True, "note": "Fine for this sponsor"})
    assert done["status"] == "approved" and done["template_id"]
    ws = ops_a.ok("GET", f"{API}/ops/projects/{a['id']}/compliance")
    assert any(t["id"] == done["template_id"] and t["project_id"] == a["id"] for t in ws["templates"])
    # Project-only: B can't use it.
    ops_b = login("b@ops.dev")
    r = ops_b.put(f"{API}/ops/projects/{setup['B']['id']}/compliance/draft",
                  json={"template_ids": [done["template_id"]], "applies_to": ["onboarding"]})
    assert r.status_code == 422
    # The requester can't review their own request.
    admin = setup["admin"]
    req2 = admin.ok("POST", f"{API}/ops/projects/{a['id']}/compliance/requests", 201,
                    json={"title": "Another", "rationale": "Another rationale here", "rules": {"assistant_model_prohibited": True},
                          "applies_to": ["assessments"]})
    r = admin.post(f"{API}/ops/compliance/requests/{req2['id']}/review", json={"approve": True, "note": "self"})
    assert r.status_code == 403


def test_assistant_recommends_but_cannot_publish(setup):
    a = setup["A"]
    c = login("a@ops.dev", a["id"])
    out = c.ok("POST", f"{API}/ops/assistant", json={"message": "Which compliance templates should this project use?", "page": "compliance"})
    assert "Clinical judgement" in out["answer"] and out["project"] == "Atlas"
    assert "nothing here changes a policy" in out["note"]
    assert c.ok("GET", f"{API}/ops/projects/{a['id']}/compliance")["current"] is None  # nothing was published
    assert isinstance(Api, type)
