"""PR 6, CodeRabbit round 27: the rollback preparation releases open staffing offers their request can no longer
take (the old API would let them be accepted); a withdrawal that finds an offer expired settles it inside its own
transaction instead of the offer response committing separately and failing the withdrawal."""
import uuid
from datetime import timedelta

from sqlalchemy import select, text

from app.core import clock
from app.core.db import SessionLocal
from app.modules.experts.models import ExpertProfile
from app.modules.workforce import interest, staffing
from app.modules.workforce.models import AllocationReservation
from app.tools import prepare_rollback
from tests.test_staffing_interest import answer, card, member, ops, request  # noqa: F401  (fixture)
from tests.test_workforce import NEXT, WED

API = "/api/v1"


def _offer(ops, name, email, hours=5, req_hours=10, expires_in_hours=48):  # noqa: F811
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": name, "capacity": 5})
    e, eid = member(ops, p, email, "R27 Person", hours=10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    req = request(ops, p, hours=req_hours)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    answer(e, o["id"], {"action": "interested", "hours": hours})
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201,
                   json={"expert_id": eid, "hours": hours, "expires_in_hours": expires_in_hours})
    return e, eid, req, offer, o


def test_rollback_preparation_releases_offers_the_request_no_longer_needs(ops):  # noqa: F811
    _e, _eid, req, offer, _o = _offer(ops, "R27 Atlas", "r27a@test.dev")
    _e2, _eid2, _req2, fits, _o2 = _offer(ops, "R27 Borealis", "r27b@test.dev")
    with SessionLocal() as db:  # the request was cut to 2h after the 5h offer (e.g. a task range change)
        db.execute(text("UPDATE staffing_requests SET minutes = 120 WHERE id = :r"), {"r": uuid.UUID(req["id"])})
        db.commit()
    assert prepare_rollback.main([]) == 0  # counts only
    with SessionLocal() as db:
        assert db.get(AllocationReservation, uuid.UUID(offer["id"])).status == "offered"
    assert prepare_rollback.main(["--apply"]) == 0
    with SessionLocal() as db:
        assert db.get(AllocationReservation, uuid.UUID(offer["id"])).status == "released"
        assert db.get(AllocationReservation, uuid.UUID(fits["id"])).status == "offered"  # still fits: kept


def test_withdrawal_settles_an_offer_that_expires_during_it(ops, monkeypatch):  # noqa: F811
    e, eid, _req, offer, _o = _offer(ops, "R27 Vela", "r27c@test.dev", expires_in_hours=1)
    clock.set_now(WED + timedelta(hours=2))  # past the deadline for the offer response...

    class Before:  # ...but not yet when the withdrawal checked it
        @staticmethod
        def now():
            return WED

    monkeypatch.setattr(interest, "clock", Before)
    with SessionLocal() as db:
        res = db.get(AllocationReservation, uuid.UUID(offer["id"]))
        expert = db.get(ExpertProfile, uuid.UUID(eid))
        from app.modules.auth.models import User

        actor = db.get(User, expert.user_id)
        interest._close_for_withdrawal(db, expert, res, actor)  # unfixed: commits on its own and raises 409
        assert res.status == "expired"
        db.rollback()  # the withdrawal fails later: nothing it settled may have been committed separately
    with SessionLocal() as db:
        assert db.scalar(select(AllocationReservation.status).where(AllocationReservation.id == uuid.UUID(offer["id"]))) == "offered"


def test_rollback_preparation_keeps_only_the_offers_a_reduced_request_still_needs(ops):  # noqa: F811
    """Round 28: two 5h offers on one 10h request cut to 5h; the oldest is kept, the other released."""
    from tests.test_staffing_interest import member as add_member

    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "R28 Atlas", "capacity": 5})
    req = request(ops, p, hours=10)
    offers = []
    for i in range(2):
        e, eid = add_member(ops, p, f"r28m{i}@test.dev", f"R28 Member {i}", hours=10)
        e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
        offers.append(ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201,
                             json={"expert_id": eid, "hours": 5}))
    with SessionLocal() as db:
        db.execute(text("UPDATE staffing_requests SET minutes = 300 WHERE id = :r"), {"r": uuid.UUID(req["id"])})
        db.commit()
    assert prepare_rollback.main(["--apply"]) == 0
    with SessionLocal() as db:
        statuses = [db.get(AllocationReservation, uuid.UUID(o["id"])).status for o in offers]
    assert statuses == ["offered", "released"]


def test_rollback_preparation_keeps_offers_awaiting_a_staffing_declaration(ops):  # noqa: F811
    """Round 29: the old API takes the declaration on the member's declarations endpoint before the expert accepts,
    so an offer awaiting one is not released."""
    from tests.test_staffing_interest import _publish_policy, member as add_member

    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "R28 Borealis", "capacity": 5})
    e, eid = add_member(ops, p, "r28decl@test.dev", "R28 Decl", hours=10)
    _publish_policy(ops, p["id"], ["client_confidentiality"], ["staffing"])
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    req = request(ops, p, hours=10)
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": 5})
    with SessionLocal() as db:
        assert staffing.unfit_offers(db) == []
    assert prepare_rollback.main(["--apply"]) == 0
    with SessionLocal() as db:
        assert db.get(AllocationReservation, uuid.UUID(offer["id"])).status == "offered"


def _members(ops, p, prefix, n):  # noqa: F811
    from tests.test_staffing_interest import member as add_member

    out = []
    for i in range(n):  # each joins with a 10h weekly commitment
        e, eid = add_member(ops, p, f"{prefix}{i}@test.dev", f"R29 Member {i}", hours=10)
        e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
        out.append(eid)
    return out


def test_rollback_preparation_releases_every_target_request_offer(ops):  # noqa: F811
    """Rounds 29 and 32: a target request's room depends on the project's committed minutes, which the admin kept on
    the older API can still change (assigning a member with recurring hours), so every target offer is released."""
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "R29 Atlas", "capacity": 5})
    a, b = _members(ops, p, "r29t", 2)
    reqs = [request(ops, p, hours=25, mode="target") for _ in range(2)]
    offers = [ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/offers", 201, json={"expert_id": eid, "hours": 5})
              for r, eid in zip(reqs, (a, b))]
    with SessionLocal() as db:
        assert {str(res.id): why for res, why in staffing.unfit_offers(db)} == {o["id"]: "target_request" for o in offers}
    assert prepare_rollback.main(["--apply"]) == 0
    with SessionLocal() as db:
        statuses = [db.get(AllocationReservation, uuid.UUID(o["id"])).status for o in offers]
    assert statuses == ["released", "released"]


def test_rollback_preparation_ignores_expired_offers_when_budgeting(ops):  # noqa: F811
    """Round 29: an older offer past its deadline (not yet swept) neither uses up the budget nor gets released; the
    live offer that fits the reduced request is kept."""
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "R29 Borealis", "capacity": 5})
    a, b = _members(ops, p, "r29e", 2)
    req = request(ops, p, hours=10)
    stale = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201,
                   json={"expert_id": a, "hours": 5, "expires_in_hours": 1})
    live = ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": b, "hours": 5})
    with SessionLocal() as db:
        db.execute(text("UPDATE staffing_requests SET minutes = 300 WHERE id = :r"), {"r": uuid.UUID(req["id"])})
        db.commit()
    clock.set_now(WED + timedelta(hours=2))
    assert prepare_rollback.main(["--apply"]) == 0
    with SessionLocal() as db:
        assert db.get(AllocationReservation, uuid.UUID(live["id"])).status == "offered"
        assert db.get(AllocationReservation, uuid.UUID(stale["id"])).status == "offered"  # left to the expiry sweep
