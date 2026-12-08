"""PR 6, CodeRabbit round 6: regressions for the offer hooks' re-read keeping this transaction's pending changes, and
the expiry sweep never waiting on an interest another transaction holds (no deadlock with a withdrawal)."""
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from tests.test_staffing_interest import answer, card, member, request
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)
from tests.test_workforce import NEXT, WED

API = "/api/v1"


def _offered(ops, email, **offer):  # noqa: F811
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": f"Atlas {email}", "capacity": 5})
    e, eid = member(ops, p, email, "Round Six", hours=10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    r = request(ops, p, hours=10)
    ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    answer(e, o["id"], {"action": "interested", "hours": 5})
    res = ops.ok("POST", f"{API}/ops/staffing-requests/{r['id']}/offers", 201, json={"expert_id": eid, "hours": 5, **offer})
    return e, r, o, res


def test_the_offer_hook_reread_keeps_pending_changes_in_the_same_transaction(ops):  # noqa: F811
    from app.modules.workforce import interest
    from app.modules.workforce.models import AllocationReservation, StaffingRequest

    _e, r, o, offer = _offered(ops, "pending-reread@test.dev")
    with SessionLocal() as db:
        req = db.get(StaffingRequest, uuid.UUID(r["id"]))
        req.status = "filled"  # pending, not flushed (sessions don't autoflush)
        res = db.get(AllocationReservation, uuid.UUID(offer["id"]))
        i = interest._for_reservation(db, res)
        assert i.id == uuid.UUID(o["id"]) and req.status == "filled"
        db.rollback()


def test_the_sweep_skips_an_offer_whose_interest_another_transaction_holds(ops):  # noqa: F811
    from app.modules.workforce import staffing
    from app.modules.workforce.models import AllocationReservation, StaffingInterest

    e, _r, o, offer = _offered(ops, "sweep-skip@test.dev", expires_in_hours=1)
    clock.set_now(WED + timedelta(hours=2))
    holder = SessionLocal()
    try:  # an expert's withdrawal holding the interest row
        holder.scalar(select(StaffingInterest).where(StaffingInterest.id == uuid.UUID(o["id"])).with_for_update(of=StaffingInterest))
        with SessionLocal() as db:
            db.execute(select(1).execution_options()).all()
            # Waiting would fail the test, not hang it. LOCAL: the setting ends with this transaction, so the pooled
            # connection goes back with its default timeout.
            db.connection().exec_driver_sql("SET LOCAL lock_timeout = '2s'")
            assert staffing.expire_offers(db) == 0
            db.commit()
            assert db.get(AllocationReservation, uuid.UUID(offer["id"])).status == "offered"
    finally:
        holder.rollback()
        holder.close()
    with SessionLocal() as db:  # once released, the next sweep closes it
        assert staffing.expire_offers(db) == 1
        db.commit()
    assert card(e)["opportunities"][0]["status"] == "interested"
