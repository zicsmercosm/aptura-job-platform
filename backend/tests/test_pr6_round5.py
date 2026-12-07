"""PR 6, CodeRabbit round 5: regressions for the shown terms a first answer must carry, the offer hooks locking the
interest row, and offers to an expert whose interest closed at the response deadline."""
import uuid
from datetime import timedelta

from app.core import clock
from app.core.db import SessionLocal
from tests.test_staffing_interest import answer, answer_raw, card, member, request
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)
from tests.test_workforce import NEXT, WED

API = "/api/v1"


def _targeted(ops, email, **req):  # noqa: F811
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": f"Atlas {email}", "capacity": 5})
    e, eid = member(ops, p, email, "Round Five", hours=10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    r = request(ops, p, hours=10, **req)
    ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})
    return e, eid, r, card(e)["opportunities"][0]


def test_a_first_answer_without_the_shown_terms_is_refused(ops):  # noqa: F811
    e, _eid, _r, o = _targeted(ops, "no-terms@test.dev")
    r = e.post(f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 5})
    assert r.status_code == 422 and r.json()["error"]["code"] == "shown_terms_required"
    assert card(e)["opportunities"][0]["status"] == "awaiting_response"
    answer(e, o["id"], {"action": "interested", "hours": 5})
    # Later answers keep the snapshot and don't need the terms again.
    e.ok("POST", f"{API}/me/staffing-opportunities/{o['id']}/respond", json={"action": "interested", "hours": 6})


def test_offer_hooks_lock_and_reread_the_interest(ops, monkeypatch):  # noqa: F811
    from app.modules.workforce import interest
    from app.modules.workforce.models import AllocationReservation

    e, eid, r, o = _targeted(ops, "hook-lock@test.dev")
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/offers", 201, json={"expert_id": eid, "hours": 5})
    with SessionLocal() as db:
        res = db.get(AllocationReservation, uuid.UUID(offer["id"]))
        seen = []
        real = db.scalar

        def spy(stmt, *a, **k):
            seen.append(stmt)
            return real(stmt, *a, **k)

        monkeypatch.setattr(db, "scalar", spy)
        assert interest._for_reservation(db, res).id == uuid.UUID(o["id"])
        stmt = seen[-1]
        assert stmt._for_update_arg is not None and stmt.get_execution_options().get("populate_existing")


def test_an_offer_after_the_response_deadline_is_linked_to_the_closed_interest(ops):  # noqa: F811
    deadline = (WED + timedelta(hours=1)).isoformat()
    e, eid, r, o = _targeted(ops, "after-deadline@test.dev", response_deadline=deadline)
    answer(e, o["id"], {"action": "interested", "hours": 5})
    clock.set_now(WED + timedelta(hours=2))  # responses closed; the request is still open
    assert answer_raw(e, o["id"], {"action": "interested", "hours": 6}).status_code == 409  # marks the interest expired
    assert card(e)["opportunities"][0]["status"] == "expired"
    offer = ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/offers", 201, json={"expert_id": eid, "hours": 5})
    assert card(e)["opportunities"][0]["status"] == "offer_issued"
    e.ok("POST", f"{API}/me/staffing-offers/{offer['id']}/respond", json={"accept": True})
    assert card(e)["opportunities"][0]["status"] == "accepted"
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{r['id']}/interest")[0]["status"] == "accepted"
