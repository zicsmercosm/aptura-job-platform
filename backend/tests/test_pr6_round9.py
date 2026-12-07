"""PR 6, CodeRabbit round 9: a decision's all-project check holds the lock every requirement creator takes (so no
requirement on another project can join between the check and the write), and a withdrawal also settles offers an
older API made without linking them to the interest."""
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.core.db import SessionLocal
from app.modules.experts.models import ExpertProfile
from tests.test_pr6_round2 import _two_projects_sharing_an_interview
from tests.test_pr6_round6 import _offered
from tests.test_project_scope import world  # noqa: F401  (fixture)
from tests.test_staffing_interest import answer, answer_raw, card
from tests.test_staffing_interest import ops  # noqa: F401  (fixture)

API = "/api/v1"


def _held_elsewhere(expert_id) -> bool:
    """Whether another transaction holds the requirement creators' lock on this expert right now."""
    with SessionLocal() as other:
        try:
            other.execute(select(ExpertProfile.id).where(ExpertProfile.id == expert_id)
                          .with_for_update(key_share=True, nowait=True))
            return False
        except OperationalError:
            return True
        finally:
            other.rollback()


def _probe_check_decide(monkeypatch, expert_id):
    from app.modules.access import resolve

    seen, orig = [], resolve.check_decide

    def probed(*a, **k):
        seen.append(_held_elsewhere(expert_id))
        return orig(*a, **k)

    monkeypatch.setattr(resolve, "check_decide", probed)
    return seen


def test_interview_decisions_check_every_project_under_the_requirement_lock(world, monkeypatch):  # noqa: F811
    admin, ea = world["admin"], world["ea"]
    iv, _c1, _c2 = _two_projects_sharing_an_interview(admin, world["ida"])
    s = ea.ok("POST", f"{API}/me/interview-catalogue/{iv['id']}/start", 201)
    seen = _probe_check_decide(monkeypatch, uuid.UUID(world["ida"]))
    admin.post(f"{API}/ops/interviews/{s['id']}/adjust", json={"extra_minutes": 0, "extend_days": 1, "reason": "Probe of the decision lock."})
    admin.post(f"{API}/ops/interviews/{s['id']}/void", json={"reason": "Probe of the decision lock."})
    admin.post(f"{API}/ops/interviews/{s['id']}/decide", json={"outcome": "passed", "reason": "Probe of the decision lock."})
    assert seen == [True, True, True]


def test_attempt_reviews_check_every_project_under_the_requirement_lock(world, monkeypatch):  # noqa: F811
    from app.modules.assessments.models import AssessmentAttempt
    from tests.test_journey import answer_quiz, setup_job

    admin, e2 = world["admin"], world["e2"]
    _quiz, job = setup_job(admin, evergreen=False, project_id=world["A"]["id"])
    app_ = e2.ok("POST", f"{API}/jobs/{job['id']}/apply", 201, json={})
    answer_quiz(e2, app_["steps"][0]["requirement_id"], correct=True)
    eid = uuid.UUID(world["id2"])
    with SessionLocal() as db:
        att_id = db.scalar(select(AssessmentAttempt.id).where(AssessmentAttempt.expert_id == eid))
    seen = _probe_check_decide(monkeypatch, eid)
    admin.post(f"{API}/ops/attempts/{att_id}/review", json={"outcome": "failed", "final_score": 10, "reason": "Probe of the decision lock."})
    assert seen == [True]


def test_adding_an_assessment_requirement_waits_for_a_decision_in_flight(world):  # noqa: F811
    from app.modules.access.resolve import lock_decision_subject
    from app.modules.assessments.service import build_requirements

    eid = uuid.UUID(world["ida"])
    decision = SessionLocal()
    try:
        lock_decision_subject(decision, eid)
        with SessionLocal() as db:
            db.connection().exec_driver_sql("SET LOCAL lock_timeout = '1s'")
            with pytest.raises(OperationalError, match="lock timeout"):
                build_requirements(db, eid, [uuid.uuid4()], membership_id=uuid.uuid4())
            db.rollback()
    finally:
        decision.rollback()
        decision.close()


def _unlink(interest_id, offer_id, offer_status="offered"):
    """What an older offer API did: the offer exists, the interest never heard of it."""
    from app.modules.workforce.models import AllocationReservation, StaffingInterest

    with SessionLocal() as db:
        i = db.get(StaffingInterest, uuid.UUID(interest_id))
        i.status, i.reservation_id = "interested", None
        db.get(AllocationReservation, uuid.UUID(offer_id)).status = offer_status
        db.commit()


def test_withdrawing_declines_an_offer_the_interest_never_linked(ops):  # noqa: F811
    from app.modules.workforce.models import AllocationReservation

    e, _r, o, offer = _offered(ops, "r9-unlinked@test.dev")
    _unlink(o["id"], offer["id"])
    answer(e, o["id"], {"action": "withdrawn"})
    assert card(e)["opportunities"][0]["status"] == "withdrawn"
    with SessionLocal() as db:
        assert db.get(AllocationReservation, uuid.UUID(offer["id"])).status == "declined"


def test_withdrawing_over_an_unlinked_accepted_offer_is_refused(ops):  # noqa: F811
    e, _r, o, offer = _offered(ops, "r9-unlinked-accepted@test.dev")
    _unlink(o["id"], offer["id"], "accepted")
    r = answer_raw(e, o["id"], {"action": "withdrawn"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "interest_closed", r.text
    assert card(e)["opportunities"][0]["status"] == "accepted"
