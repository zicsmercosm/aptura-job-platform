"""PR 6: staffing interest after a staffing request. Interest is not a commitment: it never confirms capacity on the
expert's behalf, never exceeds global capacity, and never shows a non-member the project's confidential details."""
import pytest
from sqlalchemy import func, select

from app.core import clock
from app.core.db import SessionLocal
from app.modules.notifications.models import Notification
from app.modules.workforce.models import StaffingInterest
from tests.conftest import accept_invitation
from tests.test_workforce import NEXT, WED, login_ops, ready_expert

API = "/api/v1"


@pytest.fixture
def ops():
    clock.set_now(WED)
    yield login_ops()
    clock.set_now(None)


def member(ops, project, email, name, hours, rate=60, currency="USD"):
    e, eid = ready_expert(ops, email, name)
    m = ops.ok("POST", f"{API}/ops/projects/{project['id']}/invitations", 201,
               json={"expert_id": eid, "rate": rate, "currency": currency, "weekly_hours": hours})
    accept_invitation(e, m["id"])
    ops.ok("POST", f"{API}/ops/memberships/{m['id']}/assign")
    return e, eid


def request(ops, project, hours=400, **extra):
    body = {"week_start": NEXT, "mode": "incremental", "hours": hours, "skills": ["Python"],
            "opportunity_title": "Python evaluation work", "opportunity_summary": "Review model-written Python.",
            "advertised_rate": 50, "advertised_currency": "USD", "rate_unit": "hour"} | extra
    return ops.ok("POST", f"{API}/ops/projects/{project['id']}/staffing-requests", 201, json=body)


def _card_of(e, oid):
    for w in e.ok("GET", f"{API}/me/staffing-opportunities")["weeks"]:
        for o in w["opportunities"]:
            if o["id"] == str(oid):
                return o
    return None


def _shown_terms(e, oid):
    o = _card_of(e, oid)
    return {k: o[k] for k in ("rate", "currency", "rate_unit", "rate_basis", "task_minutes")} if o else None


def answer_raw(e, oid, body):
    """Answer an opportunity as the web card does: with the terms and the offer the card currently shows."""
    o = _card_of(e, oid)
    if "shown_terms" not in body:
        body = {**body, "shown_terms": {k: o[k] for k in ("rate", "currency", "rate_unit", "rate_basis", "task_minutes")} if o else None}
    if "shown_offer_id" not in body:
        body = {**body, "shown_offer_id": o["offer_id"] if o else None}
    if "shown_version" not in body:
        body = {**body, "shown_version": o["version"] if o else None}
    return e.post(f"{API}/me/staffing-opportunities/{oid}/respond", json=body)


def answer(e, oid, body):
    r = answer_raw(e, oid, body)
    assert r.status_code == 200, r.text
    return r.json()


def card(e, request_title=None):
    weeks = e.ok("GET", f"{API}/me/staffing-opportunities")["weeks"]
    assert len(weeks) == 1 and weeks[0]["week_start"] == NEXT
    return weeks[0]


def test_unknown_availability_expert_gets_a_relevant_request_without_project_details(ops):
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas Confidential", "capacity": 5})
    r = request(ops, p)
    e, eid = ready_expert(ops, "pool@test.dev", "Pool Person")
    cands = ops.ok("GET", f"{API}/ops/staffing-requests/{r['id']}/interest-candidates")
    assert eid in [c["expert_id"] for c in cands["groups"]["unconfirmed"]]
    ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})
    w = card(e)
    o = w["opportunities"][0]
    assert o["title"] == "Python evaluation work" and not o["is_member"]
    assert "Atlas" not in str(w)
    # Unknown capacity stays unknown: a labelled illustrative target, never an assumed 40h.
    assert w["capacity"]["confirmed"] is False and w["capacity"]["confirmed_spare_minutes"] is None
    assert w["capacity"]["illustrative_target_minutes"] == 40 * 60
    assert o["rate"] == "50.00" and o["rate_indicative"] and o["rate_basis"] == "advertised"
    assert {x["code"] for x in o["requirements"]} >= {"project_invitation"}
    # Saying "interested" records interest only; availability stays unconfirmed.
    answer(e, o['id'], {"action": "interested", "hours": 10})
    assert e.ok("GET", f"{API}/me/availability/{NEXT}")["total_minutes"] is None
    resp = ops.ok("GET", f"{API}/ops/staffing-requests/{r['id']}/interest")
    assert resp[0]["status"] == "interested" and resp[0]["next_step"] == "invite_to_project"
    # Indicative earnings at the advertised rate: 10h x 50.
    assert resp[0]["potential_earnings"]["amount"] == "500.00"


def test_member_with_20_committed_confirms_40_and_offers_20(ops):
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = member(ops, p, "m@test.dev", "Member Person", hours=20, rate=60)
    r = request(ops, p)
    ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    assert o["is_member"] and o["title"] == "Atlas" and o["rate_basis"] == "engagement_terms"
    bad = answer_raw(e, o['id'], {"action": "interested", "hours": 21, "total_hours": 40})
    assert bad.status_code == 409 and bad.json()["error"]["code"] == "exceeds_spare"
    answer(e, o['id'], {"action": "interested", "hours": 20, "total_hours": 40})
    w = card(e)
    assert w["capacity"]["confirmed"] and w["capacity"]["declared_minutes"] == 2400
    assert w["capacity"]["committed_minutes"] == 1200 and w["capacity"]["confirmed_spare_minutes"] == 1200
    got = w["opportunities"][0]
    # 20h x USD 60 = USD 1,200, from the member's own engagement terms (not the advertised 50).
    assert got["potential_earnings"]["amount"] == "1200.00" and got["potential_earnings"]["currency"] == "USD"
    assert w["potential_earnings_by_currency"] == {"USD": "1200.00"}


def test_one_expert_several_requests_one_notification_and_separate_currencies(ops):
    pa = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    pb = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Borealis", "capacity": 5})
    e, eid = ready_expert(ops, "multi@test.dev", "Multi Person")
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    ra = request(ops, pa, opportunity_title="Opportunity A")
    rb = request(ops, pb, opportunity_title="Opportunity B", advertised_rate=40, advertised_currency="EUR")
    for r in (ra, rb):
        ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})
        ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})  # idempotent
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(StaffingInterest)) == 2
        assert db.scalar(select(func.count()).select_from(Notification).where(Notification.kind == "staffing_opportunity")) == 1
    w = card(e)
    assert sorted(o["title"] for o in w["opportunities"]) == ["Opportunity A", "Opportunity B"]
    a, b = sorted(w["opportunities"], key=lambda o: o["title"])
    answer(e, a['id'], {"action": "interested", "hours": 10})
    answer(e, b['id'], {"action": "interested", "hours": 10})
    # Never combined across currencies.
    assert card(e)["potential_earnings_by_currency"] == {"EUR": "400.00", "USD": "500.00"}
    # Interest isn't a reservation: both fit in 30h spare, and capacity is unchanged.
    assert card(e)["capacity"]["confirmed_spare_minutes"] == 1800
    # Update, withdraw and decline before acceptance.
    answer(e, a['id'], {"action": "interested", "hours": 12})
    answer(e, a['id'], {"action": "withdrawn"})
    answer(e, b['id'], {"action": "declined"})
    statuses = {o["title"]: o["status"] for o in card(e)["opportunities"]}
    assert statuses == {"Opportunity A": "withdrawn", "Opportunity B": "declined"}


def test_offers_never_exceed_global_capacity_and_acceptance_reduces_demand(ops):
    pa = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    pb = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Borealis", "capacity": 5})
    e, eid = member(ops, pa, "cap@test.dev", "Cap Person", hours=20)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 40})
    ra = request(ops, pa, hours=30)
    ops.ok("POST", f"{API}/ops/staffing-requests/{ra['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    answer(e, o['id'], {"action": "interested", "hours": 15})
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{ra['id']}/offers", 201, json={"expert_id": eid, "hours": 15})
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{ra['id']}/interest")[0]["status"] == "offer_issued"
    # The pending offer holds 15h: 40 - 20 committed - 15 reserved = 5h left for anything else.
    rb = request(ops, pb, hours=10, opportunity_title="Other")
    ops.ok("POST", f"{API}/ops/staffing-requests/{rb['id']}/interest", json={"expert_ids": [eid]})
    other = next(x for x in card(e)["opportunities"] if x["title"] == "Other")
    r = answer_raw(e, other['id'], {"action": "interested", "hours": 6})
    assert r.status_code == 409 and r.json()["error"]["code"] == "exceeds_spare"
    over = ops.post(f"{API}/ops/staffing-requests/{ra['id']}/offers", json={"expert_id": eid, "hours": 6})
    assert over.status_code == 409
    # Accepting the offer reduces the request's remaining demand and marks the interest accepted.
    e.ok("POST", f"{API}/me/staffing-offers/{offer['id']}/respond", json={"accept": True})
    detail = ops.ok("GET", f"{API}/ops/staffing-requests/{ra['id']}")
    assert detail["remaining_minutes"] == 15 * 60
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{ra['id']}/interest")[0]["status"] == "accepted"
    accepted = next(x for x in card(e)["opportunities"] if x["title"] == "Atlas")
    assert not accepted["can_update"] and not accepted["can_withdraw"]


def test_closed_requests_stop_taking_responses(ops):
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = ready_expert(ops, "late@test.dev", "Late Person")
    r = request(ops, p)
    ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/status", json={"status": "closed"})
    res = answer_raw(e, o['id'], {"action": "interested", "hours": 5})
    assert res.status_code == 409 and res.json()["error"]["code"] == "request_closed"
    assert card(e)["opportunities"][0]["status"] == "expired"
    t = ops.post(f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})
    assert t.status_code == 409 and t.json()["error"]["code"] == "request_closed"


def test_per_task_and_fixed_rates_show_compensation_without_an_estimate(ops):
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = ready_expert(ops, "task@test.dev", "Task Person")
    r = request(ops, p, advertised_rate=3, advertised_currency="GBP", rate_unit="task")
    ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    answer(e, o['id'], {"action": "interested", "hours": 8})
    pe = card(e)["opportunities"][0]["potential_earnings"]
    assert pe["amount"] is None and pe["method"] == "per_task" and pe["currency"] == "GBP"
    assert card(e)["potential_earnings_by_currency"] == {}


def test_bad_opportunity_settings_are_rejected(ops):
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    r = ops.post(f"{API}/ops/projects/{p['id']}/staffing-requests",
                 json={"week_start": NEXT, "hours": 10, "advertised_rate": 50})  # no currency
    assert r.status_code == 422
    r = ops.post(f"{API}/ops/projects/{p['id']}/staffing-requests",
                 json={"week_start": NEXT, "hours": 10, "response_deadline": "2026-12-20T10:00:00Z"})  # after the week starts
    assert r.status_code == 422


def test_irrelevant_experts_cant_be_targeted(ops):
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    r = request(ops, p, skills=["Clinical medicine"])
    _, eid = ready_expert(ops, "py@test.dev", "Python Only")
    res = ops.post(f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})
    assert res.status_code == 422 and res.json()["error"]["code"] == "not_relevant"


# --- CodeRabbit round 1 regressions ----------------------------------------------------------------------------------

def _publish_policy(admin, project_id, keys, applies):
    ws = admin.ok("GET", f"{API}/ops/projects/{project_id}/compliance")
    ids = [next(t["id"] for t in ws["templates"] if t["key"] == k) for k in keys]
    d = admin.ok("PUT", f"{API}/ops/projects/{project_id}/compliance/draft", json={"template_ids": ids, "applies_to": applies})
    admin.ok("POST", f"{API}/ops/projects/{project_id}/compliance/draft/{d['id']}/publish", 201,
             json={"revision": d["preview"]["revision"]})


def test_a_staffing_only_policy_is_confirmed_before_extra_hours_are_accepted(ops):
    """#51: a policy that applies only to staffing offers must be declared on acceptance, not skipped."""
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = member(ops, p, "decl@test.dev", "Decl Person", hours=10)
    _publish_policy(ops, p["id"], ["client_confidentiality"], ["staffing"])
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    req = request(ops, p, hours=10)
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 5})
    listed = next(o for o in e.ok("GET", f"{API}/me/staffing-offers") if o["id"] == offer["id"])
    keys = [d["key"] for d in listed["declarations"]]
    assert any(k.endswith("client_confidentiality") for k in keys)
    r = e.post(f"{API}/me/staffing-offers/{offer['id']}/respond", json={"accept": True})
    assert r.status_code == 409 and r.json()["error"]["findings"][0]["code"] == "project_declaration_missing"
    e.ok("POST", f"{API}/me/staffing-offers/{offer['id']}/respond", json={"accept": True, "declarations": keys})
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}")["accepted_minutes"] == 300


def test_answering_an_expired_offer_returns_the_interest_to_interested(ops):
    """Outside-diff finding: the expired-response path committed without syncing the opportunity card."""
    from datetime import timedelta

    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = member(ops, p, "late@test.dev", "Late Person", hours=10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    req = request(ops, p, hours=10)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    answer(e, o['id'], {"action": "interested", "hours": 5})
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201,
                   json={"expert_id": eid, "hours": 5, "expires_in_hours": 1})
    clock.set_now(WED + timedelta(hours=2))
    r = e.post(f"{API}/me/staffing-offers/{offer['id']}/respond", json={"accept": True})
    assert r.status_code == 409 and r.json()["error"]["code"] == "offer_expired"
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}/interest")[0]["status"] == "interested"


def test_interest_rounding_to_zero_minutes_is_rejected(ops):
    """#30: 0.001h passed validation and was stored as interest in zero minutes."""
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = member(ops, p, "zero@test.dev", "Zero Person", hours=10)
    req = request(ops, p, hours=10)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    r = answer_raw(e, o['id'], {"action": "interested", "hours": 0.001})
    assert r.status_code == 422 and card(e)["opportunities"][0]["status"] == "awaiting_response"


def test_the_expert_sees_the_rate_they_answered_with(ops):
    """#31: after answering, the card showed live project terms while ops saw the stored snapshot."""
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = ready_expert(ops, "rate@test.dev", "Rate Person")
    req = request(ops, p, hours=10, advertised_rate=50)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    answer(e, o['id'], {"action": "interested", "hours": 10})
    import uuid as _uuid

    from app.modules.workforce.models import StaffingRequest

    with SessionLocal() as db:  # ops raise the advertised rate after the expert answered
        db.get(StaffingRequest, _uuid.UUID(req["id"])).advertised_rate = 60
        db.commit()
    mine = card(e)["opportunities"][0]
    theirs = ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}/interest")[0]
    assert mine["rate"] == theirs["rate"] == "50.00"
    assert mine["potential_earnings"]["amount"] == theirs["potential_earnings"]["amount"]


def test_a_replacement_offer_after_a_decline_updates_the_interest(ops):
    """#29: offer B after the expert declined offer A was never linked, so accepting B left the interest declined."""
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = member(ops, p, "again@test.dev", "Again Person", hours=10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    req = request(ops, p, hours=20)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    answer(e, o['id'], {"action": "interested", "hours": 5})
    a = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 5})
    e.ok("POST", f"{API}/me/staffing-offers/{a['id']}/respond", json={"accept": False})
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}/interest")[0]["status"] == "declined"
    b = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 4})
    e.ok("POST", f"{API}/me/staffing-offers/{b['id']}/respond", json={"accept": True})
    row = ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}/interest")[0]
    assert row["status"] == "accepted" and row["reservation_id"] == b["id"]


def test_reads_never_report_expired_for_an_interest_that_has_an_offer(ops):
    """#32: the read path wrote "expired" (never committed) and could report it after an offer was issued."""
    from app.modules.workforce import interest

    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 5})
    e, eid = member(ops, p, "read@test.dev", "Read Person", hours=10)
    req = request(ops, p, hours=10)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    with SessionLocal() as db:
        i = db.scalar(select(StaffingInterest))
        i.status = "offer_issued"
        r = i.request
        r.status = "closed"  # no longer taking responses
        assert interest.shown_status(i) == "offer_issued"
        i.status = "interested"
        assert interest.shown_status(i) == "expired"
        before = i.status
        interest.my_opportunities(db, db.get(__import__("app.modules.experts.models", fromlist=["ExpertProfile"]).ExpertProfile, i.expert_id))
        assert i.status == before  # the read changed nothing
        db.rollback()


def test_unasked_candidates_move_up_after_the_first_page_is_asked(ops):
    """#28: with more relevant members than a page, asked rows kept the page and later members were unreachable."""
    from app.modules.workforce import interest
    from app.modules.workforce.models import StaffingRequest

    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Atlas", "capacity": 10})
    ids = [member(ops, p, f"m{i}@test.dev", f"Member {i}", hours=5)[1] for i in range(3)]
    req = request(ops, p, hours=10)
    with SessionLocal() as db:
        r = db.get(StaffingRequest, __import__("uuid").UUID(req["id"]))
        first = interest.candidates(db, r, per_group=2)
        assert first["more"]["member"] == 1 and len(first["groups"]["member"]) == 2
        asked = [c["expert_id"] for c in first["groups"]["member"]]
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": asked})
    with SessionLocal() as db:
        r = db.get(StaffingRequest, __import__("uuid").UUID(req["id"]))
        second = interest.candidates(db, r, per_group=2)
        top = second["groups"]["member"][0]
        assert top["interest_status"] is None and top["expert_id"] in set(ids) - set(asked)
