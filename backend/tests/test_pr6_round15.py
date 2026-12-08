"""PR 6, CodeRabbit round 15: migration 0017 labels every platform-level ops alert with the permission its kind is
sent for, so a revoked permission hides old talent and library alerts too, and a downgrade then re-upgrade restores
the labels it dropped."""
import importlib.util
import os
import re
import uuid
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text

from app.core import clock
from app.core.db import SessionLocal, engine
from tests.test_project_scope import login, make_ops, user_id

API = "/api/v1"
HERE = Path(__file__).resolve().parent
MIGRATION = HERE.parent / "migrations" / "versions" / "0017_notification_audience.py"


def _cfg() -> Config:
    cfg = Config(os.path.join(HERE, "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "..", "migrations"))
    return cfg


def _m0017():
    spec = importlib.util.spec_from_file_location("m0017", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _labels(uid: uuid.UUID) -> dict[str, str | None]:
    from app.modules.notifications.models import Notification

    with SessionLocal() as db:
        return {n.title: n.required_permission for n in db.scalars(select(Notification).where(Notification.user_id == uid))}


def test_every_notify_ops_kind_has_its_platform_audience_in_0017():
    """The backfill's kind table covers every kind the code sends through notify_ops, with the permission it sends."""
    m = _m0017()
    src = "\n".join(p.read_text() for p in (HERE.parent / "app").rglob("*.py"))
    for call in re.finditer(r'notify_ops(?:_projects)?\(db, (f?)"([a-z_]+)(\{?)', src):
        kind = call.group(2)
        assert kind in m.PLATFORM_AUDIENCE or any(kind.startswith(p) for p in m.PREFIX_AUDIENCE), kind
    for kind, perm in (("pilot_feedback", "library.manage"), ("policy_request", "compliance.manage"),
                       ("identity_review", "talent.manage"), ("msa_signed", "talent.manage")):
        assert m.PLATFORM_AUDIENCE[kind] == perm
        assert re.search(rf'notify_ops\(db, "{kind}".*?\)\n', src, re.S)
    assert 'permission="library.manage"' in src and 'permission="compliance.manage"' in src


def test_upgrade_labels_platform_alerts_but_not_experts_or_quarantined_rows():
    make_ops("r15-ops@ops.dev", "Platform Reader")
    uid = uuid.UUID(user_id("r15-ops@ops.dev"))
    with SessionLocal() as db:
        from app.modules.auth.models import User, UserRole
        from app.core.security import hash_password

        ex = User(email="r15-expert@ex.dev", password_hash=hash_password("password123"), full_name="Expert")
        ex.roles.append(UserRole(role="expert"))
        db.add(ex)
        db.commit()
        eid = ex.id
    cfg = _cfg()
    command.downgrade(cfg, "0016")
    try:
        with engine.begin() as conn:
            for u, kind, title, quarantined in [
                (uid, "identity_review", "ID to review: Old", False), (uid, "msa_signed", "MSA signed: Old", False),
                (uid, "pilot_feedback", "Pilot feedback: Old", False), (uid, "attempt_review", "Attempt: Old", False),
                (uid, "staffing_interest_declined", "Interest: Old", False),
                (uid, "identity_review", "Quarantined: Old", True),
                (eid, "application_review", "Your application: Old", False)]:
                link = "/expert/applications/1" if u == eid else "/ops/onboarding"
                conn.execute(text("INSERT INTO notifications (id, user_id, kind, title, body, link, created_at, "
                                  "updated_at, scope_unresolved) VALUES (:id, :u, :k, :t, '', :l, now(), now(), :q)"),
                             {"id": uuid.uuid4(), "u": u, "k": kind, "t": title, "l": link, "q": quarantined})
    finally:
        command.upgrade(cfg, "head")
    ops = _labels(uid)
    assert ops["ID to review: Old"] == ops["MSA signed: Old"] == ops["Attempt: Old"] == "talent.manage"
    assert ops["Interest: Old"] == "talent.manage"
    assert ops["Pilot feedback: Old"] == "library.manage"
    assert ops["Quarantined: Old"] is None
    assert _labels(eid)["Your application: Old"] is None
    # Without talent.manage or library.manage the ops user sees none of them; the expert still sees theirs.
    titles = {n["title"] for n in login("r15-ops@ops.dev").ok("GET", f"{API}/me/notifications")["items"]}
    assert not titles & {"ID to review: Old", "MSA signed: Old", "Pilot feedback: Old", "Attempt: Old"}
    assert "Your application: Old" in {n["title"] for n in login("r15-expert@ex.dev").ok("GET", f"{API}/me/notifications")["items"]}


def test_a_downgrade_and_reupgrade_keeps_a_revoked_holder_out_of_old_alerts():
    from app.modules.access.models import OpsPermission
    from app.modules.notifications.service import notify_ops

    make_ops("r15-talent@ops.dev", "Former Talent Owner")
    uid = uuid.UUID(user_id("r15-talent@ops.dev"))
    with SessionLocal() as db:
        db.add(OpsPermission(user_id=uid, permission="talent.manage", granted_at=clock.now()))
        db.flush()
        notify_ops(db, "identity_review", "ID to review: Round trip", "", "/ops/onboarding", project_id=None)
        notify_ops(db, "pilot_feedback", "Pilot feedback: Round trip", "", "/ops/assessments", project_id=None,
                   permission="library.manage")
        db.commit()
    before = _labels(uid)
    cfg = _cfg()
    command.downgrade(cfg, "0016")
    command.upgrade(cfg, "head")
    assert _labels(uid) == before == {"ID to review: Round trip": "talent.manage"}
    with SessionLocal() as db:
        db.scalar(select(OpsPermission).where(OpsPermission.user_id == uid)).revoked_at = clock.now()
        db.commit()
    titles = {n["title"] for n in login("r15-talent@ops.dev").ok("GET", f"{API}/me/notifications")["items"]}
    assert "ID to review: Round trip" not in titles
