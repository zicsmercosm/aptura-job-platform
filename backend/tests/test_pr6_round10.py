"""PR 6, CodeRabbit round 10: a withdrawal names the offer it saw (a replayed one can't decline a replacement offer),
an earlier unlinked acceptance never takes the link from a live successor offer, and a decline can't skip an open
offer an older API never linked."""
import uuid

from app.core.db import SessionLocal
from tests.test_pr6_round6 import _offered
from tests.test_pr6_round9 import _unlink
from tests.test_staffing_interest import answer, answer_raw, card
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)

API = "/api/v1"


def _expert_of(offer_id):
    from app.modules.workforce.models import AllocationReservation

    with SessionLocal() as db:
        return str(db.get(AllocationReservation, uuid.UUID(offer_id)).expert_id)


def _offer_status(offer_id):
    from app.modules.workforce.models import AllocationReservation

    with SessionLocal() as db:
        return db.get(AllocationReservation, uuid.UUID(offer_id)).status


def test_a_replayed_withdrawal_never_declines_a_replacement_offer(ops):  # noqa: F811
    e, r, o, first = _offered(ops, "r10-replay@test.dev")
    sent = {"action": "withdrawn", "shown_offer_id": first["id"]}
    answer(e, o["id"], sent)
    assert _offer_status(first["id"]) == "declined"
    second = ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/offers", 201,
                    json={"expert_id": _expert_of(first["id"]), "hours": 5})
    replay = answer_raw(e, o["id"], sent)  # the first response was lost; the old card retries
    assert replay.status_code == 409 and replay.json()["error"]["code"] == "offer_changed", replay.text
    assert _offer_status(second["id"]) == "offered"
    answer(e, o["id"], {"action": "withdrawn"})  # from the refreshed card: names the new offer
    assert _offer_status(second["id"]) == "declined"


def test_an_unlinked_acceptance_keeps_a_live_successor_offer_linked(ops):  # noqa: F811
    e, r, o, first = _offered(ops, "r10-successor@test.dev")
    _unlink(o["id"], first["id"], "accepted")  # an older API accepted it without telling the interest
    second = ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/offers", 201,
                    json={"expert_id": _expert_of(first["id"]), "hours": 2})
    assert card(e)["opportunities"][0]["offer_id"] == second["id"]
    resp = answer_raw(e, o["id"], {"action": "withdrawn"})
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "interest_closed", resp.text
    c = card(e)["opportunities"][0]
    assert c["status"] == "offer_issued" and c["offer_id"] == second["id"]  # link kept, so the answer below lands
    e.ok("POST", f"{API}/me/staffing-offers/{second['id']}/respond", json={"accept": True})
    assert card(e)["opportunities"][0]["status"] == "accepted"


def test_declining_the_opportunity_cant_skip_an_unlinked_open_offer(ops):  # noqa: F811
    e, _r, o, offer = _offered(ops, "r10-decline@test.dev")
    _unlink(o["id"], offer["id"])
    resp = answer_raw(e, o["id"], {"action": "declined"})
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "offer_outstanding", resp.text
    assert _offer_status(offer["id"]) == "offered" and card(e)["opportunities"][0]["status"] == "interested"
