"""PR 6, CodeRabbit round 31: an offer an older API both issued and accepted (during a rollback) never linked the
opportunity card. Once the upgraded API is back, the expiry sweep shows that acceptance on the card, so it stops
showing the expert as interested (and counting for ops) after the hours are committed."""
import uuid
from datetime import date, timedelta

from app.core import clock
from app.core.db import SessionLocal
from app.modules.projects.models import ProjectMembership
from app.modules.workforce import staffing
from app.modules.workforce.models import AllocationReservation, StaffingInterest
from tests.test_staffing_interest import answer, card, member, ops, request  # noqa: F401  (fixture)
from tests.test_workforce import NEXT

API = "/api/v1"


def test_the_sweep_shows_an_acceptance_an_older_api_never_linked(ops):  # noqa: F811
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "R31 Atlas", "capacity": 5})
    e, eid = member(ops, p, "r31@test.dev", "R31 Person", hours=10)
    e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    req = request(ops, p, hours=10)
    ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/interest", json={"expert_ids": [eid]})
    o = card(e)["opportunities"][0]
    answer(e, o["id"], {"action": "interested", "hours": 5})
    with SessionLocal() as db:  # the old API issues and accepts an offer without touching the card
        m = db.query(ProjectMembership).filter_by(project_id=uuid.UUID(p["id"]), expert_id=uuid.UUID(eid)).one()
        res = AllocationReservation(staffing_request_id=uuid.UUID(req["id"]), membership_id=m.id, expert_id=m.expert_id,
                                    week_start=date.fromisoformat(NEXT), minutes=300, status="accepted",
                                    expires_at=clock.now() + timedelta(hours=48), responded_at=clock.now())
        db.add(res)
        db.commit()
        res_id = res.id
    assert card(e)["opportunities"][0]["status"] == "interested"
    with SessionLocal() as db:
        staffing.expire_offers(db)  # the sweep the worker runs; unfixed it leaves the card on "interested"
        db.commit()
    assert card(e)["opportunities"][0]["status"] == "accepted"
    assert ops.ok("GET", f"{API}/ops/staffing-requests/{req['id']}/interest")[0]["status"] == "accepted"
    with SessionLocal() as db:
        i = db.query(StaffingInterest).filter_by(staffing_request_id=uuid.UUID(req["id"])).one()
        assert i.reservation_id == res_id
