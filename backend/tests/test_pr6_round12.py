"""PR 6, CodeRabbit round 12: closing a request keeps an earlier unlinked acceptance on the card, member-only details
follow current membership, a withdrawal names the card version it saw, and ending a membership updates the card of the
offer it released."""
import uuid

from app.core.db import SessionLocal
from tests.test_pr6_round6 import _offered
from tests.test_pr6_round9 import _unlink
from tests.test_pr6_round10 import _expert_of
from tests.test_staffing_interest import answer, answer_raw, card
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)

API = "/api/v1"


def test_closing_the_request_keeps_an_earlier_unlinked_acceptance(ops):  # noqa: F811
    e, r, o, first = _offered(ops, "r12-close@test.dev")
    _unlink(o["id"], first["id"], "accepted")
    ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/offers", 201, json={"expert_id": _expert_of(first["id"]), "hours": 2})
    ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/status", json={"status": "closed"})
    assert card(e)["opportunities"][0]["status"] == "accepted"


def _end_membership(ops, interest_id):  # noqa: F811
    from app.modules.workforce.models import StaffingInterest

    with SessionLocal() as db:
        mid = db.get(StaffingInterest, uuid.UUID(interest_id)).membership_id
    ops.ok("POST", f"{API}/ops/memberships/{mid}/end", json={"action": "remove", "reason": "Left the project."})


def test_a_removed_member_no_longer_sees_member_only_details_and_the_released_offer_leaves_the_card(ops):  # noqa: F811
    e, _r, o, _offer = _offered(ops, "r12-removed@test.dev")
    before = card(e)["opportunities"][0]
    assert before["is_member"] and before["status"] == "offer_issued"
    _end_membership(ops, o["id"])
    after = card(e)["opportunities"][0]
    assert not after["is_member"] and after["title"] == "Python evaluation work", after
    assert after["status"] != "offer_issued" and after["offer_id"] is None


def test_a_replayed_withdrawal_cant_undo_renewed_interest(ops):  # noqa: F811
    e, _r, o, offer = _offered(ops, "r12-renewed@test.dev")
    old = card(e)["opportunities"][0]
    sent = {"action": "withdrawn", "shown_offer_id": offer["id"], "shown_version": old["version"]}
    answer(e, o["id"], sent)
    answer(e, o["id"], {"action": "interested", "hours": 3})  # the expert changes their mind
    replay = answer_raw(e, o["id"], {**sent, "shown_offer_id": None})  # the lost first request, retried
    assert replay.status_code == 409 and replay.json()["error"]["code"] == "offer_changed", replay.text
    assert card(e)["opportunities"][0]["status"] == "interested"
