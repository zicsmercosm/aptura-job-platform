"""PR 6, CodeRabbit round 18: migration 0017 labels platform alerts by their back-office link, not by the recipient's
current roles, so a re-upgrade while ops roles are temporarily removed (the rollback procedure) still restores the
audience; and every notify_ops alert links into /ops/, which that condition relies on."""
import ast
import uuid
from pathlib import Path

from alembic import command
from sqlalchemy import delete, select

from app.core import clock
from app.core.db import SessionLocal
from app.modules.access.models import OpsPermission
from app.modules.auth.models import UserRole
from app.modules.notifications.service import notify_ops
from tests.test_pr6_round15 import _cfg, _labels
from tests.test_project_scope import login, make_ops, user_id

API = "/api/v1"
APP = Path(__file__).resolve().parent.parent / "app"


def _starts_with_ops(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and node.value.startswith("/ops/")
    if isinstance(node, ast.JoinedStr):
        first = node.values[0] if node.values else None
        return isinstance(first, ast.Constant) and str(first.value).startswith("/ops/")
    if isinstance(node, ast.IfExp):
        return _starts_with_ops(node.body) and _starts_with_ops(node.orelse)
    return False


def test_every_notify_ops_alert_links_into_the_back_office():
    calls = 0
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) in ("notify_ops", "notify_ops_projects"):
                if path.name == "service.py" and path.parent.name == "notifications":
                    continue  # notify_ops_projects forwards its own link argument
                link = node.args[4] if len(node.args) > 4 else next((k.value for k in node.keywords if k.arg == "link"), None)
                assert link is not None and _starts_with_ops(link), f"{path}:{node.lineno}"
                calls += 1
    assert calls >= 20


def test_reupgrade_while_ops_roles_are_removed_still_labels_their_alerts():
    make_ops("r18@ops.dev", "Compliance Owner")
    uid = uuid.UUID(user_id("r18@ops.dev"))
    with SessionLocal() as db:
        db.add(OpsPermission(user_id=uid, permission="compliance.manage", granted_at=clock.now()))
        db.flush()
        notify_ops(db, "policy_request", "Custom policy request: R18", "Atlas", "/ops/compliance",
                   project_id=None, permission="compliance.manage")
        db.commit()
    cfg = _cfg()
    command.downgrade(cfg, "0016")
    with SessionLocal() as db:  # rollback procedure: the ops role is removed while the old API runs
        db.execute(delete(UserRole).where(UserRole.user_id == uid, UserRole.role == "ops"))
        db.commit()
    command.upgrade(cfg, "head")
    assert _labels(uid) == {"Custom policy request: R18": "compliance.manage"}
    with SessionLocal() as db:  # access restored after the re-upgrade, then the permission is revoked
        db.add(UserRole(user_id=uid, role="ops"))
        db.scalar(select(OpsPermission).where(OpsPermission.user_id == uid)).revoked_at = clock.now()
        db.commit()
    titles = {n["title"] for n in login("r18@ops.dev").ok("GET", f"{API}/me/notifications")["items"]}
    assert "Custom policy request: R18" not in titles
