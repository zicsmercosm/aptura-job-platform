"""PR 6, CodeRabbit round 13: ending a membership never waits on an opportunity card a withdrawal holds (the withdrawal
holds the interest and waits for the membership, so waiting here could deadlock); the card is repaired later."""
import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from tests.test_pr6_round6 import _offered
from tests.test_staffing_interest import card
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)


def test_ending_a_membership_doesnt_wait_on_an_interest_a_withdrawal_holds(ops):  # noqa: F811
    from app.modules.auth.models import User
    from app.modules.projects import service as projects
    from app.modules.workforce import staffing
    from app.modules.workforce.models import AllocationReservation, StaffingInterest

    e, _r, o, offer = _offered(ops, "r13-deadlock@test.dev")
    with SessionLocal() as db:
        mid = db.get(StaffingInterest, uuid.UUID(o["id"])).membership_id
        actor = db.scalar(select(User).where(User.email == "ops@test.dev")) or db.scalars(select(User)).first()
        actor_id = actor.id
    holder = SessionLocal()
    try:  # an expert's withdrawal holding the interest row
        holder.scalar(select(StaffingInterest).where(StaffingInterest.id == uuid.UUID(o["id"])).with_for_update(of=StaffingInterest))
        with SessionLocal() as db:
            db.connection().exec_driver_sql("SET LOCAL lock_timeout = '2s'")  # waiting fails the test, not hangs it
            projects.end_membership(db, mid, "remove", "Left the project.", None, db.get(User, actor_id))
            db.commit()
            assert db.get(AllocationReservation, uuid.UUID(offer["id"])).status == "released"
    finally:
        holder.rollback()
        holder.close()
    with SessionLocal() as db:  # the next sweep repairs the card the removal couldn't touch
        staffing.expire_offers(db)
        db.commit()
    assert card(e)["opportunities"][0]["status"] != "offer_issued"
