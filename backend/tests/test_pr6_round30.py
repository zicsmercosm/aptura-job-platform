"""PR 6, CodeRabbit rounds 30 and 32: rollback preparation releases every target offer (its room can change while the
older API runs) and budgets incremental offers without offers that can't commit hours; acceptances serialise per
project and week, so two answers on different target requests can't both pass."""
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


def test_a_target_offer_is_released_even_when_it_fits(ops):  # noqa: F811
    """Round 32 (supersedes round 30's shared target budget): the room left when preparation runs can shrink while the
    older API serves traffic, so a target offer is released; an incremental offer that fits its request is kept."""
    p, ((_a, a), (_b, b)) = _project(ops, "R30 Atlas")  # 20h committed
    target = _offer(ops, request(ops, p, hours=40, mode="target"), a)  # 15h of room, a 5h offer
    extra = _offer(ops, request(ops, p, hours=5), b)
    assert _unfit({target["id"], extra["id"]}) == [target["id"]]


def test_an_offer_an_answer_would_release_uses_no_budget(ops):  # noqa: F811
    """Round 32: an older offer whose expert got an integrity violation confirmed after ops reviewed them is released
    on any answer (every API version), so it must not push a later valid offer out of a reduced request."""
    from app.modules.integrity.models import SubmissionSignal
    from sqlalchemy import text

    p, ((_a, a), (_b, b)) = _project(ops, "R32 Borealis")
    req = request(ops, p, hours=10)
    doomed = _offer(ops, req, a)
    live = _offer(ops, req, b)
    with SessionLocal() as db:
        db.add(SubmissionSignal(subject_type="attempt", subject_id=uuid.UUID(a), expert_id=uuid.UUID(a), kind="duplicate_file",
                                source="rule", summary="test", details={}, status="confirmed_violation"))
        db.execute(text("UPDATE staffing_requests SET minutes = 300 WHERE id = :r"), {"r": uuid.UUID(req["id"])})
        db.commit()
    with SessionLocal() as db:  # round 33: it is released too (an appeal on the older API could revive it), budget-free
        assert {str(res.id): why for res, why in staffing.unfit_offers(db) if str(res.id) in {doomed["id"], live["id"]}} == {
            doomed["id"]: "violation_not_reviewed"}
    from app.tools import prepare_rollback

    assert prepare_rollback.main(["--apply"]) == 0
    with SessionLocal() as db:  # the finding is dismissed on appeal afterwards: the doomed offer can't come back
        db.execute(text("UPDATE submission_signals SET status = 'dismissed' WHERE expert_id = :e"), {"e": uuid.UUID(a)})
        db.commit()
        assert db.get(AllocationReservation, uuid.UUID(doomed["id"])).status == "released"
        assert db.get(AllocationReservation, uuid.UUID(live["id"])).status == "offered"


def test_acceptances_on_different_target_requests_serialise_per_project_week(ops):  # noqa: F811
    p, ((_a, a), (e, b)) = _project(ops, "R30 Draco")  # 20h committed
    offer = _offer(ops, request(ops, p, hours=25, mode="target"), b)
    result = {}
    with SessionLocal() as other:  # another expert's acceptance on another target request, mid-transaction
        staffing.lock_project_commitments(other, uuid.UUID(p["id"]))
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


def test_assigning_a_member_waits_for_an_acceptance_in_progress(ops):  # noqa: F811
    """Round 34: an assignment adds recurring hours to the project's committed total, so it takes the same lock an
    acceptance holds while checking that total."""
    from tests.conftest import accept_invitation
    from tests.test_workforce import ready_expert

    p, _people = _project(ops, "R34 Atlas", n=1)
    e, eid = ready_expert(ops, "r34new@test.dev", "R34 Newcomer")
    m = ops.ok("POST", f"{API}/ops/projects/{p['id']}/invitations", 201,
               json={"expert_id": eid, "rate": 60, "currency": "USD", "weekly_hours": 10})
    accept_invitation(e, m["id"])
    result = {}
    with SessionLocal() as other:  # an acceptance holds the lock while it checks the committed total
        staffing.lock_project_commitments(other, uuid.UUID(p["id"]))
        t = threading.Thread(target=lambda: result.setdefault("r", ops.c.request("POST", f"{API}/ops/memberships/{m['id']}/assign")))
        t.start()
        wait_for_lock_waiter()  # unfixed: the assignment never waits and commits its hours mid-check
        other.commit()
    t.join(10)
    assert result["r"].status_code == 200, result["r"].text
