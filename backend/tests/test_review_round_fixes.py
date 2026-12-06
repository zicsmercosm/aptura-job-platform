"""Regression tests for review findings on the compliance, proposal and integrity refinement."""
from types import SimpleNamespace

from app.modules.assessments.grading import match_criteria
from app.modules.compliance import policy as cp
from app.modules.earnings.service import hours_unverified
from tests.conftest import make_expert
from tests.test_compliance_integrity import API, LONG, _published_form
from tests.test_journey import QUIZ, profile_body


def test_draft_save_keeps_stored_rules_and_declarations(ops):
    a = ops.ok("POST", f"{API}/ops/assessments", 201, json=QUIZ)
    policy = {"permitted_tools": "No AI tools", "rules": {"ai_written_briefs_prohibited": True},
              "declarations": [{"id": "own_work", "text": "These answers are my own work."}]}
    d = ops.ok("POST", f"{API}/ops/assessments/{a['id']}/versions?draft=true", 201, json={**QUIZ["version"], "policy": policy})
    draft = next(v for v in ops.ok("GET", f"{API}/ops/assessments/{d['id']}")["versions_full"] if v["status"] == "draft")
    # The editor sends only the text fields of the policy
    out = ops.ok("PUT", f"{API}/ops/assessment-versions/{draft['id']}",
                 json={**QUIZ["version"], "instructions": "Edited", "policy": {"permitted_tools": "No AI tools, no search"}})
    saved = next(v for v in out["versions_full"] if v["id"] == draft["id"])
    assert saved["policy"]["rules"] == {"ai_written_briefs_prohibited": True}
    assert saved["policy"]["declarations"][0]["id"] == "own_work"
    assert saved["policy"]["permitted_tools"] == "No AI tools, no search"
    # An explicit empty list still replaces them
    out = ops.ok("PUT", f"{API}/ops/assessment-versions/{draft['id']}", json={**QUIZ["version"], "policy": {"declarations": []}})
    assert next(v for v in out["versions_full"] if v["id"] == draft["id"])["policy"]["declarations"] == []


def test_withdrawn_unsubmitted_draft_stays_private(ops, expert):
    _, form = _published_form(ops)
    expert.ok("PUT", f"{API}/me/profile", json=profile_body())
    p = expert.ok("POST", f"{API}/me/proposal-forms/{form['id']}/proposals", 201, json={"role": "writer", "category": "med"})
    expert.ok("PUT", f"{API}/me/proposals/{p['id']}/draft", json={"answers": {"pitch": "Private thoughts"}})
    expert.ok("POST", f"{API}/me/proposals/{p['id']}/withdraw")
    assert all(x["id"] != p["id"] for x in ops.ok("GET", f"{API}/ops/proposals?status=withdrawn"))
    assert ops.get(f"{API}/ops/proposals/{p['id']}").status_code == 403


def test_overlong_answer_is_refused_not_truncated(ops, expert):
    _, form = _published_form(ops)
    expert.ok("PUT", f"{API}/me/profile", json=profile_body())
    p = expert.ok("POST", f"{API}/me/proposal-forms/{form['id']}/proposals", 201, json={"role": "writer", "category": "med"})
    r = expert.put(f"{API}/me/proposals/{p['id']}/draft", json={"answers": {"pitch": "alpha " * 12000}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "answer_too_long"


def test_followups_never_send_prefilled_identity_fields(ops, monkeypatch):
    from app.modules.ai_usage import service as ai_usage

    sent = {}
    monkeypatch.setattr(ai_usage, "run", lambda db, cap, ver, system, payload, *a, **k: sent.setdefault("payload", payload) and None)
    _, form = _published_form(ops)
    e = make_expert("nina@test.dev", "Nina Identity")
    e.ok("PUT", f"{API}/me/profile", json=profile_body(name="Nina Identity"))
    p = e.ok("POST", f"{API}/me/proposal-forms/{form['id']}/proposals", 201, json={"role": "writer", "category": "med"})
    keys = [d["key"] for d in e.ok("GET", f"{API}/me/proposals/{p['id']}")["required_declarations"]]
    e.ok("POST", f"{API}/me/proposals/{p['id']}/submit", json={"answers": {"pitch": LONG, "domain": "med"}, "declarations": keys})
    ops.ok("POST", f"{API}/ops/integrity/proposal/{p['id']}/followups/suggest")
    assert "Nina" not in sent["payload"] and "pitch" in sent["payload"]


def test_legacy_task_platform_hours_count_as_unverified():
    legacy = SimpleNamespace(rate_unit="hour", source="mock_task_platform", provenance={"provider": "mock"})
    manual = SimpleNamespace(rate_unit="hour", source="manual", provenance={})
    confirmed = SimpleNamespace(rate_unit="hour", source="mock_task_platform", provenance={"hours_verified": True})
    assert hours_unverified(legacy) and not hours_unverified(manual) and not hours_unverified(confirmed)


def test_checks_do_not_misfire_on_ordinary_text():
    assert not cp.sensitive_data_findings({"a": "Explain social security benefits."})
    assert cp.sensitive_data_findings({"a": "passport number 123456789"})
    assert cp.sensitive_data_findings({"a": "gb82 west 1234 5698 7654 32"})  # lowercase IBAN
    assert not cp.is_write_request("Please answer my question about payment dates")
    assert cp.is_write_request("Write my assessment answer")


def test_overlapping_criterion_names_do_not_share_a_score():
    rubric = [{"criterion": "Analysis"}, {"criterion": "Analysis (edge cases)"}]
    assert match_criteria(rubric, [{"criterion": "Analysis (edge cases)", "score": 90}]) == [None, 90]


def test_declaration_keys_carry_the_policy_version():
    d = cp.Declaration("own", "project:x", "3", "text")
    assert d.key == "project:x@3#own"


def test_null_draft_answer_is_a_blank_answer_on_submit(ops, expert):
    from tests.conftest import decl
    from tests.test_invariants import ONE_TRY, _apply, _job

    quiz = ops.ok("POST", f"{API}/ops/assessments", 201, json=ONE_TRY)
    req = _apply(expert, _job(ops, quiz["latest"]["id"]))["steps"][0]["requirement_id"]
    att = expert.ok("POST", f"{API}/assessment-requirements/{req}/start")
    r = expert.post(f"{API}/me/attempts/{att['id']}/submit", json={"answers": {"q1": "b", "q2": None}, "declarations": decl(expert, att["id"])})
    # Not rejected as malformed: the blank optional answer is graded like a missing one.
    assert r.status_code == 200, r.text


def test_support_request_keeps_the_assessment_requirement(expert):
    r = expert.ok("POST", f"{API}/me/support-requests", 201, json={
        "category": "assessment_adjustment", "message": "I need extra time for the assessment, please.",
        "context": {"assessment_requirement_id": "abc"}})
    assert r["context"].get("requirement_id") == "abc"
