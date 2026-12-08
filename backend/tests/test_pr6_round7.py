"""PR 6, CodeRabbit round 7: a withdrawal reconciles an offer another writer already closed (e.g. an older worker during
a rolling deploy that accepted or declined it without updating the interest) before acknowledging the opt-out."""
import uuid

from app.core.db import SessionLocal
from tests.test_pr6_round6 import _offered
from tests.test_staffing_interest import answer, answer_raw, card
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)


def _close_behind_the_interest(offer_id, status):
    from app.modules.workforce.models import AllocationReservation

    with SessionLocal() as db:  # what an older writer did: the offer only, the interest still says offer_issued
        db.get(AllocationReservation, uuid.UUID(offer_id)).status = status
        db.commit()


def test_withdrawing_after_an_unreconciled_acceptance_is_refused_and_shows_accepted(ops):  # noqa: F811
    e, _r, o, offer = _offered(ops, "r7-accepted@test.dev")
    _close_behind_the_interest(offer["id"], "accepted")
    assert card(e)["opportunities"][0]["status"] == "offer_issued"
    resp = answer_raw(e, o["id"], {"action": "withdrawn"})
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "interest_closed", resp.text
    assert card(e)["opportunities"][0]["status"] == "accepted"  # the reconciliation was kept


def test_withdrawing_after_an_unreconciled_decline_records_the_withdrawal(ops):  # noqa: F811
    e, _r, o, offer = _offered(ops, "r7-declined@test.dev")
    _close_behind_the_interest(offer["id"], "declined")
    answer(e, o["id"], {"action": "withdrawn"})
    assert card(e)["opportunities"][0]["status"] == "withdrawn"
