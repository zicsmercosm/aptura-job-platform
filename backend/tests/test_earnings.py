"""Milestone 5: work records, historical rates, currencies, payouts, mock provenance and missing data."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.core.security import hash_password
from app.modules.auth.models import User, UserRole
from app.modules.earnings.provider import MockTaskPlatformProvider
from app.modules.projects.models import EngagementTerms
from tests.conftest import Api, accept_invitation, assign_ops
from tests.test_workforce import ready_expert

API = "/api/v1"
SETUP = datetime(2026, 11, 4, 10, 0, tzinfo=UTC)   # Wednesday; week of Sat 31 Oct
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)     # Wednesday; current week Sat 5 Dec
W1, W2, W3 = "2026-11-14", "2026-11-21", "2026-11-28"


def login(email):
    if email == "ops2@test.dev":
        # The second approver is assigned to the projects whose records they approve, and authorises payouts.
        assign_ops(email, permissions=("finance.manage",))
    a = Api()
    a.ok("POST", f"{API}/auth/login", json={"email": email, "password": "password123"})
    return a


def second_ops():
    with SessionLocal() as db:
        u = User(email="ops2@test.dev", password_hash=hash_password("password123"), full_name="Second Ops")
        u.roles.append(UserRole(role="ops"))
        db.add(u)
        db.commit()


def engaged(ops, email, name, currency="USD", rate=40, unit_project=None):
    e, eid = ready_expert(ops, email, name)
    p = unit_project or ops.ok("POST", f"{API}/ops/projects", 201, json={"name": f"{name} project", "capacity": 5})
    m = ops.ok("POST", f"{API}/ops/projects/{p['id']}/invitations", 201, json={"expert_id": eid, "rate": rate, "currency": currency, "weekly_hours": 10})
    accept_invitation(e, m['id'])
    ops.ok("POST", f"{API}/ops/memberships/{m['id']}/assign")
    return e, eid, p, m


def test_records_snapshot_rates_and_never_mix_currencies():
    clock.set_now(SETUP)
    second_ops()
    ops = login("ops@test.dev")
    e, eid, p_usd, m_usd = engaged(ops, "earn@test.dev", "Earner Person")
    p_gbp = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "UK project", "capacity": 5})
    m_gbp = ops.ok("POST", f"{API}/ops/projects/{p_gbp['id']}/invitations", 201, json={"expert_id": eid, "rate": 30, "currency": "GBP", "weekly_hours": 5})
    accept_invitation(e, m_gbp['id'])
    ops.ok("POST", f"{API}/ops/memberships/{m_gbp['id']}/assign")
    assert e.ok("GET", f"{API}/me/earnings")["summary"] == {"available": False, "reason": "No work has been recorded for you yet"}

    clock.set_now(NOW)
    ops, ops2, e = login("ops@test.dev"), login("ops2@test.dev"), login("earn@test.dev")
    r1 = ops.ok("POST", f"{API}/ops/work-records", 201, json={"membership_id": m_usd["id"], "week_start": W1, "minutes": 600})
    assert (r1["amount"], r1["rate"], r1["currency"], r1["terms_version"]) == ("400.00", "40.00", "USD", 1)
    # Rate rises from 40 to 50 on 25 Nov; earlier weeks keep the rate in force at the time.
    with SessionLocal() as db:
        db.add(EngagementTerms(membership_id=m_usd["id"], version=2, role="expert", rate=Decimal("50"), currency="USD",
                               rate_unit="hour", weekly_hours=10, accepted_at=datetime(2026, 11, 25, tzinfo=UTC)))
        db.commit()
    r2 = ops.ok("POST", f"{API}/ops/work-records", 201, json={"membership_id": m_usd["id"], "week_start": W3, "minutes": 90})
    assert (r2["amount"], r2["terms_version"]) == ("75.00", 2)
    r3 = ops.ok("POST", f"{API}/ops/work-records", 201, json={"membership_id": m_gbp["id"], "week_start": W1, "minutes": 300})
    assert ops.post(f"{API}/ops/work-records", json={"membership_id": m_usd["id"], "week_start": W1, "minutes": 60}).json()["error"]["code"] == "already_recorded"
    assert ops.post(f"{API}/ops/work-records", json={"membership_id": m_usd["id"], "week_start": "2026-12-12", "minutes": 60}).status_code == 422

    r = ops.post(f"{API}/ops/work-records/{r1['id']}/decide", json={"approve": True})
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval"
    for rec in (r1, r2, r3):
        ops2.ok("POST", f"{API}/ops/work-records/{rec['id']}/decide", json={"approve": True})
    s = e.ok("GET", f"{API}/me/earnings")["summary"]
    assert s["available"] and s["by_currency"]["USD"]["pending"] == "475.00" and s["by_currency"]["GBP"]["pending"] == "150.00"
    assert "total" not in s  # never summed across currencies


def test_mock_provider_is_deterministic_labelled_and_never_double_counts():
    p = MockTaskPlatformProvider()
    import uuid as _uuid

    mid = _uuid.UUID("11111111-1111-1111-1111-111111111111")
    assert p.fetch_week(mid, date(2026, 11, 14)) == p.fetch_week(mid, date(2026, 11, 14))
    weeks = [p.fetch_week(mid, date(2026, 1, 3) + timedelta(weeks=i)) for i in range(40)]
    assert any(w is None for w in weeks) and all(w.simulated for w in weeks if w)

    clock.set_now(SETUP)
    second_ops()
    ops = login("ops@test.dev")
    _, _, _, m1 = engaged(ops, "mock1@test.dev", "Mock One")
    _, _, _, m2 = engaged(ops, "mock2@test.dev", "Mock Two")
    clock.set_now(NOW)
    ops = login("ops@test.dev")
    ops.ok("POST", f"{API}/ops/work-records", 201, json={"membership_id": m1["id"], "week_start": W2, "minutes": 120, "note": "Entered manually"})
    first = ops.ok("POST", f"{API}/ops/task-platform/import", json={"week_start": W2})
    expected = sum(1 for m in (m2,) if p.fetch_week(_uuid.UUID(m["id"]), date.fromisoformat(W2)))
    assert first["simulated"] and first["already_recorded"] == 1 and first["created"] == expected
    assert first["created"] + first["unavailable"] == 1
    again = ops.ok("POST", f"{API}/ops/task-platform/import", json={"week_start": W2})
    assert again["created"] == 0 and again["already_recorded"] == 1 + first["created"]
    recs = ops.ok("GET", f"{API}/ops/work-records")
    mock = [r for r in recs if r["source"] == "mock_task_platform"]
    assert all(r["simulated"] and r["provenance"]["provider"] == "mock_task_platform" for r in mock)
    assert len({(r["membership_id"], r["week_start"]) for r in recs}) == len(recs)


def test_payout_periods_states_and_late_approval():
    clock.set_now(SETUP)
    second_ops()
    ops = login("ops@test.dev")
    _, _, pw, mw = engaged(ops, "weekly@test.dev", "Weekly Person")
    _, _, pm, mm = engaged(ops, "monthly@test.dev", "Monthly Person")
    ops.ok("PUT", f"{API}/ops/projects/{pm['id']}/payment-policy", json={"payment_frequency": "monthly", "monthly_cutoff_day": 25})
    clock.set_now(NOW)
    ops, ops2 = login("ops@test.dev"), login("ops2@test.dev")
    ids = {}
    for m, w in ((mw, W1), (mw, W2), (mm, W1), (mm, W3)):
        ids[(m["id"], w)] = ops.ok("POST", f"{API}/ops/work-records", 201, json={"membership_id": m["id"], "week_start": w, "minutes": 60})["id"]
    for k in [(mw["id"], W1), (mm["id"], W1), (mm["id"], W3)]:
        ops2.ok("POST", f"{API}/ops/work-records/{ids[k]}/decide", json={"approve": True})

    # 9 Dec: weekly W1 closed; monthly W1 (Fri 20 Nov <= 25th) is November; W3 (Fri 4 Dec) is December, still open.
    prepared = ops.ok("POST", f"{API}/ops/payouts/prepare", json={})
    assert sorted(p["period"] for p in prepared) == ["month:2026-11", "week:2026-11-14"]
    assert ops.ok("POST", f"{API}/ops/payouts/prepare", json={}) == []  # idempotent
    weekly = next(p for p in prepared if p["frequency"] == "weekly")
    r = ops.post(f"{API}/ops/payouts/{weekly['id']}/advance", json={"status": "approved"})
    assert r.status_code == 403  # the preparer can't authorise
    ops2.ok("POST", f"{API}/ops/payouts/{weekly['id']}/advance", json={"status": "approved"})
    assert ops.post(f"{API}/ops/payouts/{weekly['id']}/advance", json={"status": "paid", "payment_reference": "X"}).status_code == 409
    ops.ok("POST", f"{API}/ops/payouts/{weekly['id']}/advance", json={"status": "processing"})
    assert ops.post(f"{API}/ops/payouts/{weekly['id']}/advance", json={"status": "paid"}).status_code == 422
    paid = ops.ok("POST", f"{API}/ops/payouts/{weekly['id']}/advance", json={"status": "paid", "payment_reference": "SIM-0001"})
    assert paid["status"] == "paid"

    # A late approval for W2 goes into the next run's payout and keeps its own week.
    ops2.ok("POST", f"{API}/ops/work-records/{ids[(mw['id'], W2)]}/decide", json={"approve": True})
    late = ops.ok("POST", f"{API}/ops/payouts/prepare", json={})
    assert [p["period"] for p in late] == ["week:2026-11-21"]
    w = login("weekly@test.dev").ok("GET", f"{API}/me/earnings")
    by_week = {r["week_start"]: r["payment_status"] for r in w["records"]}
    assert by_week == {W1: "paid", W2: "pending"}
    assert w["summary"]["by_currency"]["USD"]["paid"] == "40.00"
    # Monthly December period opens for payout only after the 25 Dec cutoff.
    assert ops.ok("POST", f"{API}/ops/payouts/prepare", json={"as_of": "2026-12-26T09:00:00Z"})[0]["period"] == "month:2026-12"


def test_missing_weeks_and_feedback_visibility():
    clock.set_now(SETUP)
    second_ops()
    ops = login("ops@test.dev")
    _, _, _, m = engaged(ops, "fb@test.dev", "Feedback Person")
    other, _, _, _ = engaged(ops, "fb2@test.dev", "Other Person")
    clock.set_now(NOW)
    ops, ops2, e = login("ops@test.dev"), login("ops2@test.dev"), login("fb@test.dev")
    ops.ok("POST", f"{API}/ops/work-records", 201, json={"membership_id": m["id"], "week_start": W2, "minutes": 120})
    view = e.ok("GET", f"{API}/me/earnings")
    missing = {x["week_start"] for x in view["not_reported"]}
    assert W1 in missing and W3 in missing and W2 not in missing  # shown as not reported, not as 0
    f = ops.ok("POST", f"{API}/ops/performance-feedback", 201, json={"membership_id": m["id"], "rating": 4, "comments": "Clear, careful work"})
    assert e.ok("GET", f"{API}/me/earnings")["feedback"] == []  # drafts are not visible
    ops2.ok("POST", f"{API}/ops/performance-feedback/{f['id']}/publish")
    fb = e.ok("GET", f"{API}/me/earnings")["feedback"]
    assert fb[0]["rating"] == 4 and not fb[0]["simulated"]
    o = login("fb2@test.dev").ok("GET", f"{API}/me/earnings")
    assert o["feedback"] == [] and o["records"] == []
    with SessionLocal() as db:
        assert db.scalar(select(User.id).where(User.email == "ops2@test.dev"))


def test_engagement_bounds_rejection_correction_and_bad_units():
    """Review fixes: weeks outside the engagement or before any accepted terms are refused; a rejected record can be
    corrected back to submitted and approved; an unsupported rate unit is reported per membership, not fatal."""
    clock.set_now(SETUP)
    second_ops()
    ops = login("ops@test.dev")
    _e, _eid, _p, m = engaged(ops, "bounds@test.dev", "Bounds Person")
    _e2, _eid2, _p2, m2 = engaged(ops, "unit@test.dev", "Daily Person")
    with SessionLocal() as db:
        t = db.scalar(select(EngagementTerms).where(EngagementTerms.membership_id == m2["id"]))
        t.rate_unit = "day"
        db.commit()
    clock.set_now(NOW)
    ops, ops2 = login("ops@test.dev"), login("ops2@test.dev")
    r = ops.post(f"{API}/ops/work-records", json={"membership_id": m["id"], "week_start": "2026-10-24", "minutes": 60})
    assert r.status_code == 409 and r.json()["error"]["code"] == "outside_engagement"  # before assignment on 4 Nov

    rec = ops.ok("POST", f"{API}/ops/work-records", 201, json={"membership_id": m["id"], "week_start": W1, "minutes": 3600})
    ops2.ok("POST", f"{API}/ops/work-records/{rec['id']}/decide", json={"approve": False, "reason": "60 hours is a typo"})
    fixed = ops2.ok("POST", f"{API}/ops/work-records/{rec['id']}/correct", json={"minutes": 360, "reason": "Timesheet says 6 hours"})
    assert fixed["status"] == "submitted" and fixed["amount"] == "240.00"
    assert ops2.post(f"{API}/ops/work-records/{rec['id']}/decide", json={"approve": True}).status_code == 403  # corrector can't approve
    assert ops.ok("POST", f"{API}/ops/work-records/{rec['id']}/decide", json={"approve": True})["status"] == "approved"

    out = ops.ok("POST", f"{API}/ops/task-platform/import", json={"week_start": W2})
    assert [f["code"] for f in out["failed"]] in ([], ["unsupported_unit"])  # never a 4xx/5xx for the whole batch
