"""PR 6, CodeRabbit round 35: assignment and project date/status changes take the project row FOR NO KEY UPDATE and
then the commitment lock, so they wait for a staffing acceptance without deadlocking its allocation insert (which takes
FOR KEY SHARE on the project row); the 0013 downgrade refuses to drop scoped-access data without an explicit opt-in."""
import threading
import uuid
from datetime import date

import pytest
from alembic import command

from app.core import clock
from app.core.db import SessionLocal
from app.modules.access.models import OpsPermission
from app.modules.projects.models import ProjectMembership
from app.modules.workforce import staffing
from app.modules.workforce.models import WeeklyAllocation
from tests.conftest import accept_invitation
from tests.test_pr6_round22 import wait_for_lock_waiter
from tests.test_pr6_round15 import _cfg
from tests.test_project_scope import make_ops, user_id
from tests.test_staffing_interest import member, ops  # noqa: F401  (fixture)
from tests.test_workforce import NEXT, ready_expert

API = "/api/v1"
NEXT_DATE = date.fromisoformat(NEXT)


def _acceptance_inserting(p, eid):
    """A session that acts like a staffing acceptance: holds the commitment lock, then (later) inserts an allocation."""
    s = SessionLocal()
    staffing.lock_project_commitments(s, uuid.UUID(p["id"]))
    m = s.query(ProjectMembership).filter_by(project_id=uuid.UUID(p["id"]), expert_id=uuid.UUID(eid)).one()
    return s, m


def _insert_allocation(s, m):
    s.add(WeeklyAllocation(membership_id=m.id, expert_id=m.expert_id, project_id=m.project_id, week_start=NEXT_DATE,
                           minutes=60, kind="one_off", source_ref="reservation:r35", state="committed"))
    s.flush()  # the project foreign key takes FOR KEY SHARE on the project row


def _run(fn):
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", fn()))
    t.start()
    return t, out


def test_an_assignment_waiting_for_an_acceptance_does_not_deadlock_its_insert(ops):  # noqa: F811
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "R35 Atlas", "capacity": 5})
    _e, a = member(ops, p, "r35a@test.dev", "R35 Member", hours=10)
    e, b = ready_expert(ops, "r35b@test.dev", "R35 Newcomer")
    inv = ops.ok("POST", f"{API}/ops/projects/{p['id']}/invitations", 201,
                 json={"expert_id": b, "rate": 60, "currency": "USD", "weekly_hours": 10})
    accept_invitation(e, inv["id"])
    s, m = _acceptance_inserting(p, a)
    try:
        t, out = _run(lambda: ops.c.request("POST", f"{API}/ops/memberships/{inv['id']}/assign"))
        wait_for_lock_waiter()  # the assignment holds the project row and waits for the commitment lock
        _insert_allocation(s, m)  # unfixed (FOR UPDATE on the project row): deadlock, one side aborted
        s.commit()
    finally:
        s.close()
    t.join(15)
    assert out["r"].status_code == 200, out["r"].text


def test_a_project_date_change_waits_for_an_acceptance_in_progress(ops):  # noqa: F811
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "R35 Borealis", "capacity": 5})
    _e, a = member(ops, p, "r35c@test.dev", "R35 Member", hours=10)
    s, m = _acceptance_inserting(p, a)
    try:
        t, out = _run(lambda: ops.c.request("PUT", f"{API}/ops/projects/{p['id']}",
                                            json={"name": "R35 Borealis", "capacity": 5, "end_date": "2030-12-31"}))
        wait_for_lock_waiter()  # unfixed: the date change never waits for the commitment lock
        _insert_allocation(s, m)
        s.commit()
    finally:
        s.close()
    t.join(15)
    assert out["r"].status_code == 200, out["r"].text


def test_reopening_a_project_waits_for_an_acceptance_in_progress(ops):  # noqa: F811
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "R35 Cygnus", "capacity": 5})
    _e, a = member(ops, p, "r35d@test.dev", "R35 Member", hours=10)
    s, m = _acceptance_inserting(p, a)
    try:
        t, out = _run(lambda: ops.c.request("POST", f"{API}/ops/projects/{p['id']}/status", json={"status": "open"}))
        wait_for_lock_waiter()  # unfixed: the status change never waits
        _insert_allocation(s, m)
        s.commit()
    finally:
        s.close()
    t.join(15)
    assert out["r"].status_code == 200, out["r"].text


def test_the_0013_downgrade_refuses_to_drop_scoped_access_data(monkeypatch):
    make_ops("r35@ops.dev", "R35 Holder")
    with SessionLocal() as db:
        db.add(OpsPermission(user_id=uuid.UUID(user_id("r35@ops.dev")), permission="compliance.manage", granted_at=clock.now()))
        db.commit()
    monkeypatch.delenv("APTURA_ALLOW_DESTRUCTIVE_DOWNGRADE", raising=False)
    cfg = _cfg()
    try:
        with pytest.raises(RuntimeError, match="delegated ops permission"):
            command.downgrade(cfg, "0012")  # unfixed: drops the permissions without asking
    finally:
        command.upgrade(cfg, "head")
    with SessionLocal() as db:
        assert db.query(OpsPermission).filter_by(user_id=uuid.UUID(user_id("r35@ops.dev"))).count() == 1
