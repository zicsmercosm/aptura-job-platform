"""PR 6, CodeRabbit round 4: regressions for the terms shown at a first staffing answer, lapsed or released offers
that must not count as interest, the sweep repairing links left by another writer, and withdraw lock order."""
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from tests.test_staffing_interest import card, member, request
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)
from tests.test_workforce import NEXT, WED

API = "/api/v1"


def _shown(o):
    return {k: o[k] for k in ("rate", "currency", "rate_unit", "rate_basis", "task_minutes")}


def _targeted(ops, email, hours=10):  # noqa: F811
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": f"Atlas {email}", "capacity": 5})
    e, eid = member(ops, p, email, "Round Four", hours=hours)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    req = request(ops, p, hours=10)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    return p, e, eid, req, card(e)["opportunities"][0]


def _set_member_rate(eid, rate):
    from app.modules.projects.models import ProjectMembership

    with SessionLocal() as db:
        m = db.scalar(select(ProjectMembership).where(ProjectMembership.expert_id == uuid.UUID(eid)))
        next(t for t in reversed(m.terms) if t.accepted_at is not None).rate = rate
        db.commit()


def test_a_first_answer_is_refused_when_the_terms_changed_after_the_card_loaded(ops):  # noqa: F811
    _p, e, eid, req, o = _targeted(ops, "shown-terms@test.dev")
    _set_member_rate(eid, 75)  # changes after the card was loaded
    r = e.post(f"{API}/me/staffing-opportunities/{o['id']}/respond",
               json={"action": "interested", "hours": 5, "shown_terms": _shown(o)})
    assert r.status_code == 409 and r.json()["error"]["code"] == "terms_changed"
    fresh = card(e)["opportunities"][0]
    assert fresh["status"] == "awaiting_response" and fresh["rate"] == "75.00"
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond",
         json={"action": "interested", "hours": 5, "shown_terms": _shown(fresh)})
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}/interest")[0]["rate"] == "75.00"
    # Later answers keep the snapshot, so stale shown terms don't matter any more.
    _set_member_rate(eid, 90)
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond",
         json={"action": "interested", "hours": 6, "shown_terms": _shown(fresh)})


def test_a_lapsed_offer_does_not_turn_a_withdrawal_back_into_interest(ops):  # noqa: F811
    from app.modules.workforce import staffing

    _p, e, eid, req, o = _targeted(ops, "lapsed-withdrawn@test.dev")
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 5})
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "withdrawn"})
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 5, "expires_in_hours": 1})
    clock.set_now(WED + timedelta(hours=2))
    with SessionLocal() as db:
        staffing.expire_offers(db)
        db.commit()
    assert card(e)["opportunities"][0]["status"] == "withdrawn"
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}/interest")[0]["status"] == "withdrawn"


def test_a_lapsed_offer_to_an_expert_who_never_answered_leaves_them_unanswered(ops):  # noqa: F811
    from app.modules.workforce import staffing
    from app.modules.workforce.models import StaffingInterest

    _p, e, eid, req, o = _targeted(ops, "lapsed-unanswered@test.dev")
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 5, "expires_in_hours": 1})
    clock.set_now(WED + timedelta(hours=2))
    with SessionLocal() as db:
        staffing.expire_offers(db)
        db.commit()
    with SessionLocal() as db:
        i = db.get(StaffingInterest, uuid.UUID(o["id"]))
        assert (i.status, i.reservation_id, i.responded_at) == ("awaiting_response", None, None)
    assert card(e)["opportunities"][0]["status"] == "awaiting_response"


def test_the_sweep_repairs_an_interest_whose_offer_another_writer_expired(ops):  # noqa: F811
    from app.modules.workforce import staffing
    from app.modules.workforce.models import AllocationReservation

    _p, e, eid, req, o = _targeted(ops, "repair@test.dev")
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 5})
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 5})
    with SessionLocal() as db:  # an older worker expires the reservation without touching the interest
        db.get(AllocationReservation, uuid.UUID(offer["id"])).status = "expired"
        db.commit()
    assert card(e)["opportunities"][0]["status"] == "offer_issued"
    with SessionLocal() as db:
        staffing.expire_offers(db)
        db.commit()
    assert card(e)["opportunities"][0]["status"] == "interested"


def test_withdrawing_with_an_offer_locks_the_membership_before_the_offer(ops, monkeypatch):  # noqa: F811
    from app.modules.workforce import interest
    from app.modules.projects.models import ProjectMembership
    from app.modules.workforce.models import AllocationReservation

    _p, e, eid, req, o = _targeted(ops, "lock-order@test.dev")
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 5})
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 5})
    order = []
    real = interest.get_locked

    def spy(db, model, key):
        order.append(model.__name__)
        return real(db, model, key)

    monkeypatch.setattr(interest, "get_locked", spy)
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "withdrawn"})
    assert ProjectMembership.__name__ in order
    assert order.index(ProjectMembership.__name__) < order.index(AllocationReservation.__name__)
