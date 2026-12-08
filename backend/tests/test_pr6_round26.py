"""PR 6, CodeRabbit round 26: creating a task-based staffing request takes the project-row lock and reads the
minutes-per-task range under it, so a concurrent range change can't leave the new request on the old target."""
import threading
import uuid

from sqlalchemy import select, text

from app.core.db import SessionLocal
from app.modules.projects.models import Project
from app.modules.workforce.models import StaffingRequest
from tests.test_pr6_round22 import wait_for_lock_waiter
from tests.test_task_based import ops, project  # noqa: F401  (fixture)
from tests.test_workforce import NEXT

API = "/api/v1"


def test_task_request_created_during_a_range_change_uses_the_new_range(ops):  # noqa: F811
    p = project(ops, name="R26 tasks")  # 10-15 minutes per task
    result = {}
    with SessionLocal() as other:  # a project edit holds the project lock and raises the range to 10-30
        other.execute(select(Project.id).where(Project.id == uuid.UUID(p["id"])).with_for_update())
        other.execute(text("UPDATE projects SET max_minutes_per_task = 30 WHERE id = :p"), {"p": uuid.UUID(p["id"])})
        t = threading.Thread(target=lambda: result.setdefault("r", ops.c.request(
            "POST", f"{API}/ops/projects/{p['id']}/staffing-requests", json={"week_start": NEXT, "tasks": 40})))
        t.start()
        wait_for_lock_waiter()  # unfixed: creation reads the old range and never waits, and this fails
        other.commit()
    t.join(10)
    assert result["r"].status_code == 201, result["r"].text
    with SessionLocal() as db:
        r = db.get(StaffingRequest, uuid.UUID(result["r"].json()["id"]))
        assert r.minutes == 40 * 30
