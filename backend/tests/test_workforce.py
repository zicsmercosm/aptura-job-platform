"""Milestone 2: weekly calendar, availability, carry-forward, staffing offers and the scheduler."""
import threading
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.core.errors import DomainError
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile
from app.modules.notifications.models import Notification
from app.modules.workforce import calendar, scheduler, staffing
from tests.conftest import accept_invitation, admin_api, make_expert
from tests.test_journey import profile_body

API = "/api/v1"
# Wednesday 9 Dec 2026, 10:00 London (GMT). Current week starts Sat 5 Dec; next week Sat 12 Dec.
WED = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
NEXT = "2026-12-12"


def ready_expert(ops, email: str, name: str):
    e = make_expert(email, name)
    e.ok("PUT", f"{API}/me/profile", json=profile_body(name=name, phone=f"+44 7700 9{abs(hash(email)) % 100000:05d}"))
    eid = e.ok("GET", f"{API}/auth/me")["expert_id"]
    o = ops.ok("POST", f"{API}/ops/offers", 201, json={"expert_id": eid})
    e.ok("POST", f"{API}/me/offers/{o['id']}/respond", json={"accept": True})
    idv = e.ok("POST", f"{API}/me/identity", 201, files={"file": ("id.pdf", b"%PDF-1.4 x" + eid.encode(), "application/pdf")})
    ops.ok("POST", f"{API}/ops/identity/{idv['id']}/review", json={"verify": True})
    t = e.ok("GET", f"{API}/me/onboarding")["msa"]["template"]["id"]
    e.ok("POST", f"{API}/me/contracts/sign", 201, json={"template_id": t, "typed_name": name, "consent": True})
    return e, eid


def assign(ops, e, eid, project_id, hours=20):
    m = ops.ok("POST", f"{API}/ops/projects/{project_id}/invitations", 201, json={"expert_id": eid, "rate": 40, "weekly_hours": hours})
    accept_invitation(e, m['id'])
    return ops.ok("POST", f"{API}/ops/memberships/{m['id']}/assign")


@pytest.fixture
def wed():
    clock.set_now(WED)
    yield WED
    clock.set_now(None)


def login_ops():
    from tests.conftest import Api

    a = Api()
    a.ok("POST", f"{API}/auth/login", json={"email": "ops@test.dev", "password": "password123"})
    return a


# --- Calendar ---------------------------------------------------------------------------------------------------

def test_week_boundaries_in_operational_timezone():
    # Friday 23:59:59 London is still the week of Sat 5 Dec; Saturday 00:00 starts the next one.
    assert calendar.week_start_for(datetime(2026, 12, 11, 23, 59, 59, tzinfo=UTC)) == date(2026, 12, 5)
    assert calendar.week_start_for(datetime(2026, 12, 12, 0, 0, tzinfo=UTC)) == date(2026, 12, 12)
    # In summer (BST, UTC+1) Friday 23:30 UTC is already Saturday 00:30 in London.
    assert calendar.week_start_for(datetime(2027, 6, 11, 23, 30, tzinfo=UTC)) == date(2027, 6, 12)
    start, _end = calendar.bounds(date(2027, 6, 12))
    assert start == datetime(2027, 6, 11, 23, 0, tzinfo=UTC)
    # DST weeks are not 168 hours long.
    s, e = calendar.bounds(date(2027, 3, 27))
    assert e - s == timedelta(hours=167)
    s, e = calendar.bounds(date(2026, 10, 24))
    assert e - s == timedelta(hours=169)
    assert calendar.prompt_phase(datetime(2026, 12, 9, 12, tzinfo=UTC)) == "prompt"
    assert calendar.prompt_phase(datetime(2026, 12, 10, 12, tzinfo=UTC)) == "reminder"
    assert calendar.prompt_phase(datetime(2026, 12, 11, 12, tzinfo=UTC)) == "urgent"
    assert calendar.prompt_phase(datetime(2026, 12, 12, 12, tzinfo=UTC)) == "none"


# --- Availability ---------------------------------------------------------------------------------------------

def test_confirm_same_more_less_and_review(wed):
    ops = login_ops()
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Annotation", "capacity": 5})
    e, eid = ready_expert(ops, "a@test.dev", "Ada Lovelace")
    assign(ops, e, eid, p["id"], hours=20)

    nxt = e.ok("GET", f"{API}/me/availability/next")
    assert nxt["week_start"] == NEXT and nxt["phase"] == "prompt" and nxt["timezone"] == "Europe/London"
    assert nxt["committed_minutes"] == 1200 and nxt["source"] == "assumed_from_commitments" and nxt["spare_minutes"] == 0
    assert nxt["commitments"][0]["project_name"] == "Annotation"

    same = e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 20})
    assert same["source"] == "confirmed_same" and same["spare_minutes"] == 0
    assert e.ok("GET", f"{API}/me/availability/next")["phase"] == "none"  # banner replaced by the summary
    more = e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    assert more["source"] == "confirmed_increase" and more["spare_minutes"] == 600 and more["review_status"] == "none"
    less = e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 15})
    assert less["source"] == "confirmed_decrease" and less["shortfall_minutes"] == 300 and less["spare_minutes"] == 0
    assert less["review_status"] == "needs_review"
    zero = e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 0})
    assert zero["total_minutes"] == 0 and zero["shortfall_minutes"] == 1200

    reviews = ops.ok("GET", f"{API}/ops/availability-reviews")
    assert len(reviews) == 1 and "shortfall" in reviews[0]["reason"]
    ops.ok("POST", f"{API}/ops/availability-reviews/{reviews[0]['id']}/resolve", json={"note": "Replacement found"})
    assert ops.ok("GET", f"{API}/ops/availability-reviews") == []

    # Past weeks are closed; weeks must start on Saturday.
    r = e.put(f"{API}/me/availability/2026-11-28", json={"hours": 10})
    assert r.status_code == 409 and r.json()["error"]["code"] == "week_closed"
    assert e.put(f"{API}/me/availability/2026-12-13", json={"hours": 10}).status_code == 422
    # Changing the current week after it started is allowed but flagged late; a late reduction needs review.
    e.ok("PUT", f"{API}/me/availability/2026-12-05", json={"hours": 25})
    late = e.ok("PUT", f"{API}/me/availability/2026-12-05", json={"hours": 22})
    assert late["late"] and late["review_status"] == "needs_review" and "after the week started" in late["review_reason"]


def test_unknown_is_not_zero_and_banner_phases(wed):
    e = make_expert("n@test.dev", "New Person")
    e.ok("PUT", f"{API}/me/profile", json=profile_body(name="New Person", phone="+44 7700 900999"))
    nxt = e.ok("GET", f"{API}/me/availability/next")
    assert nxt["total_minutes"] is None and nxt["spare_minutes"] is None and nxt["source"] == "unknown"
    clock.set_now(WED + timedelta(days=2))  # Friday
    assert e.ok("GET", f"{API}/me/availability/next")["phase"] == "urgent"
    assert e.ok("GET", f"{API}/me/availability/next?preview_phase=reminder")["phase"] == "reminder"  # local demo only


def test_rollover_carries_commitments_only_and_is_idempotent(wed):
    ops = login_ops()
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Carry project", "capacity": 5})
    e1, id1 = ready_expert(ops, "c1@test.dev", "Carry One")
    e2, id2 = ready_expert(ops, "c2@test.dev", "Carry Two")
    e3, _id3 = ready_expert(ops, "c3@test.dev", "No Commitments")
    assign(ops, e1, id1, p["id"], 20)
    m2 = assign(ops, e2, id2, p["id"], 10)
    # e2 is removed before next week: their commitment must not carry forward.
    ops.ok("POST", f"{API}/ops/memberships/{m2['id']}/end", json={"action": "remove", "reason": "Scope reduced"})

    sat = datetime(2026, 12, 12, 0, 5, tzinfo=UTC)
    first = admin_api().ok("POST", f"{API}/ops/scheduler/run", json={"at": sat.isoformat()})
    roll = next(j for j in first["ran"] if j["job"] == "week_rollover")
    assert roll["result"] == {"week_start": NEXT, "allocations_created": 1, "carried_forward": 1}
    again = admin_api().ok("POST", f"{API}/ops/scheduler/run", json={"at": sat.isoformat()})
    assert not [j for j in again["ran"] if j["job"] == "week_rollover"]

    clock.set_now(sat + timedelta(hours=1))
    c1 = e1.ok("GET", f"{API}/me/availability/{NEXT}")
    assert c1["source"] == "carried_forward" and c1["total_minutes"] == 1200 and c1["spare_minutes"] == 0 and c1["carried"]
    c2 = e2.ok("GET", f"{API}/me/availability/{NEXT}")
    assert c2["committed_minutes"] == 0 and c2["total_minutes"] is None
    c3 = e3.ok("GET", f"{API}/me/availability/{NEXT}")
    assert c3["source"] == "unknown" and c3["total_minutes"] is None


def test_prompts_dedupe_and_catch_up(wed):
    ops = login_ops()
    e = make_expert("p@test.dev", "Prompt Person")
    e.ok("PUT", f"{API}/me/profile", json=profile_body(name="Prompt Person", phone="+44 7700 900111"))
    ran = admin_api().ok("POST", f"{API}/ops/scheduler/run", json={"at": WED.isoformat()})["ran"]
    assert [j["job"] for j in ran if j["job"].startswith("availability")] == ["availability_prompt"]
    assert not [j for j in admin_api().ok("POST", f"{API}/ops/scheduler/run", json={"at": WED.isoformat()})["ran"] if j["job"].startswith("availability")]
    # Missing Thursday entirely: Friday's run claims both and sends only the urgent notice.
    ran = admin_api().ok("POST", f"{API}/ops/scheduler/run", json={"at": (WED + timedelta(days=2)).isoformat()})["ran"]
    assert [j["job"] for j in ran if j["job"].startswith("availability")] == ["availability_reminder", "availability_urgent"]
    with SessionLocal() as db:
        uid = db.scalar(select(ExpertProfile.user_id).where(ExpertProfile.full_name == "Prompt Person"))
        kinds = [n.kind for n in db.scalars(select(Notification).where(Notification.user_id == uid))]
    assert kinds.count("availability_prompt") == 1 and kinds.count("availability_urgent") == 1
    assert "availability_reminder" not in kinds


def test_profile_refresh_reminders(wed):
    e = make_expert("r@test.dev", "Refresh Person")
    e.ok("PUT", f"{API}/me/profile", json=profile_body(name="Refresh Person", phone="+44 7700 900222"))
    with SessionLocal() as db:
        p = db.scalar(select(ExpertProfile).where(ExpertProfile.full_name == "Refresh Person"))
        p.profile_confirmed_at = WED - timedelta(days=91)
        db.commit()
        uid = p.user_id
    assert e.ok("GET", f"{API}/me/profile-refresh")["due"] is True

    def run(at):
        with SessionLocal() as db:
            scheduler.run_due(db, at)
            db.commit()
            return len(db.scalars(select(Notification).where(Notification.user_id == uid, Notification.kind == "profile_refresh")).all())
    assert run(WED) == 1
    assert run(WED + timedelta(hours=5)) == 1  # deduplicated within the reminder interval
    assert run(WED + timedelta(days=7)) == 2
    clock.set_now(WED + timedelta(days=7))
    e.ok("POST", f"{API}/auth/login", json={"email": "r@test.dev", "password": "password123"})
    fresh = e.ok("POST", f"{API}/me/profile-refresh/confirm")
    assert fresh["due"] is False and fresh["days_until_due"] >= 89


# --- Staffing -------------------------------------------------------------------------------------------------

def test_staffing_offer_accept_and_guards(wed):
    ops = login_ops()
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Staffed project", "capacity": 5})
    e, eid = ready_expert(ops, "s@test.dev", "Staff Member")
    _outsider, oid = ready_expert(ops, "o@test.dev", "Not On Project")
    assign(ops, e, eid, p["id"], 20)
    req = ops.ok("POST", f"{API}/ops/projects/{p['id']}/staffing-requests", 201,
                 json={"week_start": NEXT, "mode": "incremental", "hours": 8, "skills": ["python"]})
    assert req["remaining_minutes"] == 480

    r = ops.post(f"{API}/ops/staffing-requests/{req['id']}/offers", json={"expert_id": eid, "hours": 8})
    assert r.status_code == 409 and r.json()["error"]["blocked_by"][0]["code"] == "availability_unconfirmed"
    r = ops.post(f"{API}/ops/staffing-requests/{req['id']}/offers", json={"expert_id": oid, "hours": 4})
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_on_project"

    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    r = ops.post(f"{API}/ops/staffing-requests/{req['id']}/offers", json={"expert_id": eid, "hours": 12})
    codes = {b["code"] for b in r.json()["error"]["blocked_by"]}
    assert r.status_code == 409 and codes == {"insufficient_capacity", "exceeds_request"}
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 8})
    cap = e.ok("GET", f"{API}/me/availability/{NEXT}")
    assert cap["reserved_minutes"] == 480 and cap["spare_minutes"] == 120

    detail = ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}")
    assert detail["pending_minutes"] == 480 and detail["remaining_minutes"] == 0
    assert detail["team"][0]["name"] == "Staff Member" and "python" in detail["team"][0]["matched_skills"]

    offers = e.ok("GET", f"{API}/me/staffing-offers")
    assert offers[0]["status"] == "offered"
    e.ok("POST", f"{API}/me/staffing-offers/{offer['id']}/respond", json={"accept": True})
    cap = e.ok("GET", f"{API}/me/availability/{NEXT}")
    assert cap["committed_minutes"] == 1680 and cap["reserved_minutes"] == 0 and cap["spare_minutes"] == 120
    assert {c["project_name"]: c["one_off_minutes"] for c in cap["commitments"]} == {"Staffed project": 480}
    detail = ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}")
    assert detail["status"] == "filled" and detail["accepted_minutes"] == 480
    r = e.post(f"{API}/me/staffing-offers/{offer['id']}/respond", json={"accept": True})
    assert r.status_code == 409  # already accepted, no double allocation


def test_offer_expiry_releases_capacity(wed):
    ops = login_ops()
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Expiry project", "capacity": 5})
    e, eid = ready_expert(ops, "x@test.dev", "Expiring Offer")
    assign(ops, e, eid, p["id"], 10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 20})
    req = ops.ok("POST", f"{API}/ops/projects/{p['id']}/staffing-requests", 201, json={"week_start": NEXT, "hours": 10})
    o = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 10, "expires_in_hours": 1})
    clock.set_now(WED + timedelta(hours=2))
    assert e.ok("GET", f"{API}/me/availability/{NEXT}")["spare_minutes"] == 600
    r = e.post(f"{API}/me/staffing-offers/{o['id']}/respond", json={"accept": True})
    assert r.status_code == 409 and r.json()["error"]["code"] == "offer_expired"


def test_concurrent_offers_cannot_overbook(wed):
    ops = login_ops()
    p1 = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Race one", "capacity": 5})
    p2 = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Race two", "capacity": 5})
    e, eid = ready_expert(ops, "race@test.dev", "Race Expert")
    assign(ops, e, eid, p1["id"], 10)
    assign(ops, e, eid, p2["id"], 10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})  # 10h spare
    reqs = [ops.ok("POST", f"{API}/ops/projects/{p['id']}/staffing-requests", 201, json={"week_start": NEXT, "hours": 8})
            for p in (p1, p2)]
    with SessionLocal() as db:
        actor_id = db.scalar(select(User.id).where(User.email == "ops@test.dev"))
    barrier = threading.Barrier(2)
    results: list[str] = []

    def go(request_id):
        with SessionLocal() as db:
            actor = db.get(User, actor_id)
            barrier.wait()
            try:
                staffing.offer(db, uuid.UUID(request_id), uuid.UUID(eid), 8, actor)
                db.commit()
                results.append("ok")
            except DomainError as exc:
                db.rollback()
                results.append(exc.blocked_by[0].code if exc.blocked_by else exc.code)

    threads = [threading.Thread(target=go, args=(r["id"],)) for r in reqs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["insufficient_capacity", "ok"]
    cap = e.ok("GET", f"{API}/me/availability/{NEXT}")
    assert cap["reserved_minutes"] == 480 and cap["spare_minutes"] == 120


def test_ops_capacity_overview(wed):
    ops = login_ops()
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Overview project", "capacity": 5})
    e, eid = ready_expert(ops, "ov@test.dev", "Overview Expert")
    assign(ops, e, eid, p["id"], 20)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 12})
    ov = ops.ok("GET", f"{API}/ops/capacity?week_start={NEXT}")
    row = ov["experts"][0]
    assert row["name"] == "Overview Expert" and row["shortfall_minutes"] == 480 and row["review_status"] == "needs_review"
    assert ov["totals"]["committed_minutes"] == 1200


def test_closed_project_blocks_offers_and_acceptance(wed):
    ops = login_ops()
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Closing project", "capacity": 5})
    e, eid = ready_expert(ops, "c@test.dev", "Closing Member")
    assign(ops, e, eid, p["id"], 10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 20})
    req = ops.ok("POST", f"{API}/ops/projects/{p['id']}/staffing-requests", 201, json={"week_start": NEXT, "hours": 8})
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 5})
    ops.ok("POST", f"{API}/ops/projects/{p['id']}/status", json={"status": "closed"})
    r = e.post(f"{API}/me/staffing-offers/{offer['id']}/respond", json={"accept": True})
    assert r.status_code == 409 and r.json()["error"]["code"] in ("request_closed", "not_on_project")
    assert e.ok("GET", f"{API}/me/availability/{NEXT}")["committed_minutes"] in (0, 600)  # no one-off hours were added
    assert all(c["one_off_minutes"] == 0 for c in e.ok("GET", f"{API}/me/availability/{NEXT}")["commitments"])
