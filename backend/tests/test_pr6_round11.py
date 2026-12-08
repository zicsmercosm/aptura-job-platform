"""PR 6, CodeRabbit round 11: unlinked offers past their deadline never block an answer, and a linked newer offer that
lapses leaves the card on an earlier unlinked acceptance rather than reopening it."""
from datetime import timedelta

from app.core import clock
from app.core.db import SessionLocal
from tests.test_pr6_round6 import _offered
from tests.test_pr6_round9 import _unlink
from tests.test_pr6_round10 import _expert_of, _offer_status
from tests.test_staffing_interest import answer, card
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)
from tests.test_workforce import WED

API = "/api/v1"


def test_an_elapsed_unlinked_offer_doesnt_block_a_decline(ops):  # noqa: F811
    e, _r, o, offer = _offered(ops, "r11-elapsed@test.dev", expires_in_hours=1)
    _unlink(o["id"], offer["id"])
    clock.set_now(WED + timedelta(hours=2))  # past the deadline, before the sweep
    try:
        answer(e, o["id"], {"action": "declined"})
        assert card(e)["opportunities"][0]["status"] == "declined" and _offer_status(offer["id"]) == "expired"
    finally:
        clock.set_now(WED)


def test_a_lapsed_successor_leaves_the_card_on_the_earlier_acceptance(ops):  # noqa: F811
    from app.modules.workforce import staffing

    e, r, o, first = _offered(ops, "r11-lapsed@test.dev")
    _unlink(o["id"], first["id"], "accepted")  # an older API accepted it without telling the interest
    second = ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/offers", 201,
                    json={"expert_id": _expert_of(first["id"]), "hours": 2, "expires_in_hours": 1})
    assert card(e)["opportunities"][0]["offer_id"] == second["id"]
    clock.set_now(WED + timedelta(hours=2))
    try:
        with SessionLocal() as db:
            assert staffing.expire_offers(db) == 1
            db.commit()
        c = card(e)["opportunities"][0]
        assert c["status"] == "accepted", c
    finally:
        clock.set_now(WED)
