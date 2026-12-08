"""PR 6, CodeRabbit round 24: an offer withdrawal that waited for the job lock re-reads the offer under its own lock
(an acceptance meanwhile is not overwritten); a quarantined personal alert stays visible to an ops user who is also an
expert, and the rollback tool keeps it."""
import threading
import uuid

from sqlalchemy import select, text

from app.core.db import SessionLocal, engine
from app.modules.auth.models import UserRole
from app.modules.jobs.models import Job
from app.modules.notifications.models import Notification
from app.modules.onboarding.models import Offer
from app.tools import prepare_rollback
from tests.test_pr6_round22 import wait_for_lock_waiter
from tests.test_pr6_round23 import _application
from tests.test_project_scope import login, user_id, world  # noqa: F401  (fixture)

API = "/api/v1"


def test_offer_accepted_while_withdrawal_waits_is_not_overwritten(world):  # noqa: F811
    job, app, eid = _application(world, "r24offer@test.dev")
    with SessionLocal() as db:
        db.execute(text("UPDATE applications SET status = 'accepted' WHERE id = :a"), {"a": uuid.UUID(app["id"])})
        db.commit()
    o = world["admin"].ok("POST", f"{API}/ops/offers", 201, json={"expert_id": eid, "application_id": app["id"], "rate": 40})
    ops_a = login("a@ops.dev")
    expert = login("r24offer@test.dev")
    result = {}
    with SessionLocal() as other:  # a job edit holds the job lock; the project stays A
        other.execute(select(Job.id).where(Job.id == uuid.UUID(job["id"])).with_for_update())
        t = threading.Thread(target=lambda: result.setdefault("r", ops_a.c.request(
            "POST", f"{API}/ops/offers/{o['id']}/withdraw?reason=R24")))
        t.start()
        wait_for_lock_waiter()  # the withdrawal has loaded the offer (sent) and waits for the job lock
        expert.ok("POST", f"{API}/me/offers/{o['id']}/respond", json={"accept": True})
        other.commit()
    t.join(10)
    assert result["r"].status_code == 409, result["r"].text
    with SessionLocal() as db:
        assert db.get(Offer, uuid.UUID(o["id"])).status == "accepted"


def test_quarantined_personal_alert_stays_with_an_expert_who_is_also_ops(world):  # noqa: F811
    eid_user = uuid.UUID(user_id("ma@test.dev"))
    with engine.begin() as conn:  # written by an older API while the role was removed: quarantine default
        for title, link in [("R24 personal invite", "/expert/projects"), ("R24 personal no link", None),
                            ("R24 old staff alert", "/ops/jobs/x")]:
            conn.execute(text("INSERT INTO notifications (id, user_id, kind, title, body, link, created_at, updated_at) "
                              "VALUES (:id, :u, 'project_invitation', :t, '', :l, now(), now())"),
                         {"id": uuid.uuid4(), "u": eid_user, "t": title, "l": link})
    with SessionLocal() as db:  # the ops role is restored
        db.add(UserRole(user_id=eid_user, role="ops"))
        db.commit()
    titles = {n["title"] for n in login("ma@test.dev").ok("GET", f"{API}/me/notifications?limit=200")["items"]}
    assert {"R24 personal invite", "R24 personal no link"} <= titles
    assert "R24 old staff alert" not in titles
    # A later rollback cleanup keeps the personal ones and drops the staff alert.
    assert prepare_rollback.main(["--staff-alerts", "--apply"]) == 0
    with SessionLocal() as db:
        left = set(db.scalars(select(Notification.title).where(Notification.title.like("R24 %"))))
    assert left == {"R24 personal invite", "R24 personal no link"}


def test_rollback_cleanup_also_drops_staff_alerts_of_a_former_ops_user(world):  # noqa: F811
    """Round 25: an account that lost the ops role before the rollback keeps no staff alert the old API would show."""
    from sqlalchemy import delete

    ub = uuid.UUID(user_id("b@ops.dev"))
    b = uuid.UUID(world["B"]["id"])
    with SessionLocal() as db:
        from app.modules.notifications.service import notify

        notify(db, ub, "application_new", "R25 applicant alert", link=f"/ops/jobs/{uuid.uuid4()}", project_id=b)
        notify(db, ub, "policy_request", "R25 platform alert", link="/ops/compliance", required_permission="compliance.manage")
        notify(db, ub, "profile_refresh", "R25 personal", link="/expert/profile")
        db.execute(delete(UserRole).where(UserRole.user_id == ub, UserRole.role == "ops"))  # demoted earlier
        db.commit()
    with SessionLocal() as db:
        assert prepare_rollback.count_hidden(db) >= 2  # hidden by the scoped inbox, so counted without --staff-alerts too
    assert prepare_rollback.main(["--staff-alerts", "--apply"]) == 0
    with SessionLocal() as db:
        left = set(db.scalars(select(Notification.title).where(Notification.title.like("R25 %"))))
    assert left == {"R25 personal"}
