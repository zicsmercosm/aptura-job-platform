"""PR 6: task-based projects. Ops set a minimum and maximum time per task; capacity stays in minutes. Demand can be
given in tasks (planned at the slowest pace), and experts see a range of expected tasks and earnings, labelled as an
estimate because pay is per accepted task. Hourly projects are unchanged."""
import pytest

from app.core import clock
from tests.conftest import accept_invitation
from tests.test_workforce import NEXT, WED, login_ops, ready_expert

API = "/api/v1"
TASK = {"pay_basis": "task", "min_minutes_per_task": 10, "max_minutes_per_task": 15, "default_rate": 4.5}


@pytest.fixture
def ops():
    clock.set_now(WED)
    yield login_ops()
    clock.set_now(None)


def project(ops, name="Vela tasks", **extra):
    return ops.ok("POST", f"{API}/ops/projects", 201, json={"name": name, "capacity": 5, **TASK, **extra})


def test_task_based_project_needs_a_valid_minutes_per_task_range(ops):
    p = project(ops)
    assert p["pay_basis"] == "task" and (p["min_minutes_per_task"], p["max_minutes_per_task"]) == (10, 15)
    for bad, code in (({"min_minutes_per_task": None, "max_minutes_per_task": None}, "minutes_per_task_required"),
                      ({"min_minutes_per_task": 20, "max_minutes_per_task": 15}, "invalid_minutes_per_task")):
        r = ops.post(f"{API}/ops/projects", json={"name": "Bad tasks", "capacity": 5, **TASK, **bad})
        assert r.status_code == 422 and r.json()["error"]["code"] == code
    # Hourly stays the default, and an hourly project carries no task range.
    h = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Hourly", "capacity": 5, "min_minutes_per_task": 5,
                                                         "max_minutes_per_task": 9})
    assert h["pay_basis"] == "hour" and h["min_minutes_per_task"] is None
    # Updating without pay_basis keeps it task-based (older clients don't send it).
    full = ops.ok("GET", f"{API}/ops/projects/{p['id']}")
    body = {k: full[k] for k in ("name", "description", "capacity", "mandatory_skills", "preferred_skills", "domains",
                                 "min_years_experience", "default_rate", "currency", "weekly_hours")}
    out = ops.ok("PUT", f"{API}/ops/projects/{p['id']}", json=body)
    assert out["pay_basis"] == "task" and out["max_minutes_per_task"] == 15


def test_invitations_default_to_the_projects_pay_basis(ops):
    p = project(ops)
    e, eid = ready_expert(ops, "t1@test.dev", "Task One")
    m = ops.ok("POST", f"{API}/ops/projects/{p['id']}/invitations", 201, json={"expert_id": eid, "rate": 4.5})
    assert m["terms"]["rate_unit"] == "task"
    h = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Hourly", "capacity": 5})
    m2 = ops.ok("POST", f"{API}/ops/projects/{h['id']}/invitations", 201, json={"expert_id": eid, "rate": 40})
    assert m2["terms"]["rate_unit"] == "hour"


def test_demand_in_tasks_is_planned_at_the_slowest_pace_and_only_on_task_projects(ops):
    p = project(ops)
    r = ops.ok("POST", f"{API}/ops/projects/{p['id']}/staffing-requests", 201,
               json={"week_start": NEXT, "tasks": 400, "skills": ["Python"]})
    # 400 tasks x 15 min (the maximum) = 6,000 minutes, so enough hours are planned even at the slow end.
    assert r["required_minutes"] == 6000 and r["required_tasks"] == 400
    assert r["remaining_tasks"] == {"min": 400, "max": 600} and r["task_minutes"] == {"min": 10, "max": 15}
    h = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Hourly", "capacity": 5})
    bad = ops.post(f"{API}/ops/projects/{h['id']}/staffing-requests", json={"week_start": NEXT, "tasks": 10})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "not_task_based"
    both = ops.post(f"{API}/ops/projects/{p['id']}/staffing-requests", json={"week_start": NEXT, "tasks": 10, "hours": 5})
    assert both.status_code == 422 and both.json()["error"]["code"] == "hours_or_tasks"


def test_expert_sees_a_range_of_tasks_and_earnings_and_ops_see_the_same(ops):
    p = project(ops)
    r = ops.ok("POST", f"{API}/ops/projects/{p['id']}/staffing-requests", 201, json={
        "week_start": NEXT, "tasks": 300, "skills": ["Python"], "opportunity_title": "Per-task review batch",
        "advertised_rate": 4.5, "advertised_currency": "USD"})
    e, eid = ready_expert(ops, "t2@test.dev", "Task Two")
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 10})
    cands = ops.ok("GET", f"{API}/ops/staffing-requests/{r['id']}/interest-candidates")
    c = next(c for g in cands["groups"].values() for c in g if c["expert_id"] == eid)
    # 10 spare hours: 600 / 15 = 40 tasks at the slowest pace, 600 / 10 = 60 at the fastest.
    assert c["spare_tasks"] == {"min": 40, "max": 60} and cands["task_minutes"] == {"min": 10, "max": 15}
    ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})
    o = e.ok("GET", f"{API}/me/staffing-opportunities")["weeks"][0]["opportunities"][0]
    assert o["rate_unit"] == "task" and o["task_minutes"] == {"min": 10, "max": 15}
    assert o["potential_earnings"]["method"] == "per_task_estimate" and o["potential_earnings"]["amount"] is None
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 6})
    w = e.ok("GET", f"{API}/me/staffing-opportunities")["weeks"][0]
    pe = w["opportunities"][0]["potential_earnings"]
    # 6h = 360 min: 24-36 tasks x USD 4.50 = USD 108.00-162.00, labelled as an estimate paid per accepted task.
    assert pe["expected_tasks"] == {"min": 24, "max": 36}
    assert (pe["amount"], pe["amount_max"], pe["currency"]) == ("108.00", "162.00", "USD")
    assert "Paid per accepted task" in pe["note"]
    assert w["potential_earnings_by_currency"] == {"USD": "108.00-162.00"}
    resp = ops.ok("GET", f"{API}/ops/staffing-requests/{r['id']}/interest")[0]
    assert resp["potential_earnings"]["amount_max"] == "162.00"


def test_the_range_is_snapshotted_with_the_answer(ops):
    p = project(ops)
    r = ops.ok("POST", f"{API}/ops/projects/{p['id']}/staffing-requests", 201, json={
        "week_start": NEXT, "tasks": 100, "skills": ["Python"], "advertised_rate": 4.5, "advertised_currency": "USD"})
    e, eid = ready_expert(ops, "t3@test.dev", "Task Three")
    ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})
    oid = e.ok("GET", f"{API}/me/staffing-opportunities")["weeks"][0]["opportunities"][0]["id"]
    e.ok("POST", f"{API}/me/staffing-opportunities/{oid}/respond", json={"action": "interested", "hours": 5})
    # Ops later change the range: the expert's recorded answer keeps the estimate it was given.
    full = ops.ok("GET", f"{API}/ops/projects/{p['id']}")
    body = {k: full[k] for k in ("name", "description", "capacity", "mandatory_skills", "preferred_skills", "domains",
                                 "min_years_experience", "default_rate", "currency", "weekly_hours")}
    ops.ok("PUT", f"{API}/ops/projects/{p['id']}", json=body | {"min_minutes_per_task": 30, "max_minutes_per_task": 60})
    resp = ops.ok("GET", f"{API}/ops/staffing-requests/{r['id']}/interest")[0]
    assert resp["potential_earnings"]["task_minutes"] == {"min": 10, "max": 15}
    assert resp["potential_earnings"]["expected_tasks"] == {"min": 20, "max": 30}


def test_ranking_shows_expected_tasks_and_filters_on_the_safe_end(ops):
    p = project(ops, mandatory_skills=["Python"])
    e, eid = ready_expert(ops, "t4@test.dev", "Task Four")
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 5})  # 300 min: 20-30 tasks
    out = ops.ok("GET", f"{API}/ops/projects/{p['id']}/matches")
    assert out["pay_basis"] == "task" and out["task_minutes"] == {"min": 10, "max": 15}
    row = next(x for x in out["results"] if x["expert_id"] == eid)
    assert row["availability"]["spare_tasks"] == {"min": 20, "max": 30}
    ids = lambda **q: [x["expert_id"] for x in ops.ok("GET", f"{API}/ops/projects/{p['id']}/matches", params=q)["results"]]
    assert eid in ids(min_spare_tasks=20) and eid not in ids(min_spare_tasks=25)  # 25 fits only at the fast end
    h = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Hourly", "capacity": 5})
    bad = ops.get(f"{API}/ops/projects/{h['id']}/matches", params={"min_spare_tasks": 5})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "not_task_based"
    assert ops.ok("GET", f"{API}/ops/projects/{h['id']}/matches")["task_minutes"] is None


def test_task_based_member_work_is_paid_per_task(ops):
    p = project(ops)
    e, eid = ready_expert(ops, "t5@test.dev", "Task Five")
    m = ops.ok("POST", f"{API}/ops/projects/{p['id']}/invitations", 201, json={"expert_id": eid, "rate": 4.5, "weekly_hours": 10})
    accept_invitation(e, m["id"])
    ops.ok("POST", f"{API}/ops/memberships/{m['id']}/assign")
    rec = ops.ok("POST", f"{API}/ops/work-records", 201, json={"membership_id": m["id"], "week_start": "2026-12-05", "units": 40})
    assert rec["rate_unit"] == "task" and rec["amount"] == "180.00"
