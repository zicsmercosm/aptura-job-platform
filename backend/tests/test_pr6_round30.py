"""PR 6, CodeRabbit round 30: rollback preparation keeps only offers that fit in any answer order (incremental offers
count toward the project's week total that target requests check, and the smallest kept target binds every later
offer); acceptances serialise per project and week, so two answers on different target requests can't both pass."""
import threading
import uuid

from app.core.db import SessionLocal
from app.modules.projects.models import ProjectMembership
from app.modules.workforce import staffing
from app.modules.workforce.models import AllocationReservation, WeeklyAllocation
from tests.test_pr6_round22 import wait_for_lock_waiter
from tests.test_staffing_interest import member, ops, request  # noqa: F401  (fixture)
from tests.test_workforce import NEXT

API = "/api/v1"


def _project(ops, name, n=2):  # noqa: F811
    """A project whose n members each joined with a 10h weekly commitment (so n*10h committed in NEXT)."""
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": name, "capacity": 5})
    people = []
    for i in range(n):
        e, eid = member(ops, p, f"{name.replace(' ', '').lower()}{i}@test.dev", f"{name} {i}", hours=10)
        e.ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
        people.append((e, eid))
    return p, people


def _offer(ops, req, eid, hours=5):  # noqa: F811
    return ops.ok("POST", f"{API}/ops/staffing-requests/{req['id']}/offers", 201, json={"expert_id": eid, "hours": hours})


def _unfit(ids):
    with SessionLocal() as db:
        return [str(res.id) for res, _ in staffing.unfit_offers(db) if str(res.id) in ids]


def test_an_incremental_offer_counts_against_an_earlier_target_offer(ops):  # noqa: F811
    p, ((_a, a), (_b, b)) = _project(ops, "R30 Atlas")  # 20h committed
    target = _offer(ops, request(ops, p, hours=25, mode="target"), a)
    extra = _offer(ops, request(ops, p, hours=5), b)  # accepted first, it would take the project to the 25h target
    assert _unfit({target["id"], extra["id"]}) == [extra["id"]]


def test_a_target_offer_counts_an_earlier_incremental_offer(ops):  # noqa: F811
    p, ((_a, a), (_b, b)) = _project(ops, "R30 Borealis")
    extra = _offer(ops, request(ops, p, hours=5), a)
    target = _offer(ops, request(ops, p, hours=25, mode="target"), b)
    assert _unfit({target["id"], extra["id"]}) == [target["id"]]


def test_the_smallest_kept_target_binds_a_later_larger_one(ops):  # noqa: F811
    """Target A (25h) keeps the oldest offer; target B (30h) must not keep one too: if B's expert answers first, the
    old API would still accept A's offer and commit 30h, which the upgraded API refuses for A."""
    p, ((_a, a), (_b, b)) = _project(ops, "R30 Cygnus")
    first = _offer(ops, request(ops, p, hours=25, mode="target"), a)
    second = _offer(ops, request(ops, p, hours=30, mode="target"), b)
    assert _unfit({first["id"], second["id"]}) == [second["id"]]


def test_acceptances_on_different_target_requests_serialise_per_project_week(ops):  # noqa: F811
    p, ((_a, a), (e, b)) = _project(ops, "R30 Draco")  # 20h committed
    offer = _offer(ops, request(ops, p, hours=25, mode="target"), b)
    result = {}
    with SessionLocal() as other:  # another expert's acceptance on another target request, mid-transaction
        staffing.lock_project_week(other, uuid.UUID(p["id"]), NEXT_DATE)
        m = other.query(ProjectMembership).filter_by(project_id=uuid.UUID(p["id"]), expert_id=uuid.UUID(a)).one()
        other.add(WeeklyAllocation(membership_id=m.id, expert_id=m.expert_id, project_id=m.project_id, week_start=NEXT_DATE,
                                   minutes=300, kind="one_off", source_ref="reservation:other", state="committed"))
        other.flush()
        t = threading.Thread(target=lambda: result.setdefault("r", e.c.request(
            "POST", f"{API}/me/staffing-offers/{offer['id']}/respond", json={"accept": True})))
        t.start()
        wait_for_lock_waiter()  # unfixed: the answer reads 20h committed without waiting and commits 30h
        other.commit()
    t.join(10)
    assert result["r"].status_code == 409, result["r"].text
    assert result["r"].json()["error"]["code"] == "request_filled"
    with SessionLocal() as db:
        assert db.get(AllocationReservation, uuid.UUID(offer["id"])).status == "released"


from datetime import date  # noqa: E402

NEXT_DATE = date.fromisoformat(NEXT)
