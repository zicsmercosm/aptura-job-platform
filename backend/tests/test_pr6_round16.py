"""PR 6, CodeRabbit round 16: revoking a delegated permission is bound to the grant the admin saw. A stale page can't
revoke a replacement grant made by another admin after it loaded."""
import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.audit.models import AuditEvent
from tests.conftest import admin_api
from tests.test_project_scope import make_ops, user_id

API = "/api/v1"


def _grants(admin, uid: str, perm: str) -> list[dict]:
    u = next(x for x in admin.ok("GET", f"{API}/admin/ops-users")["users"] if x["id"] == uid)
    return [p for p in u["permissions"] if p["permission"] == perm]


def test_a_stale_toggle_cant_revoke_a_regranted_permission():
    make_ops("r16@ops.dev", "Delegated Reviewer")
    uid = user_id("r16@ops.dev")
    first, second = admin_api(), admin_api()
    first.ok("POST", f"{API}/admin/ops-users/{uid}/permissions", 201, json={"permission": "compliance.manage"})
    seen = next(p for p in _grants(first, uid, "compliance.manage") if p["active"])["id"]  # first admin's page
    # Another admin revokes and re-grants meanwhile.
    second.ok("DELETE", f"{API}/admin/ops-users/{uid}/permissions/compliance.manage?grant_id={seen}")
    second.ok("POST", f"{API}/admin/ops-users/{uid}/permissions", 201, json={"permission": "compliance.manage"})
    replacement = next(p for p in _grants(second, uid, "compliance.manage") if p["active"])["id"]
    assert replacement != seen
    r = first.c.request("DELETE", f"{API}/admin/ops-users/{uid}/permissions/compliance.manage?grant_id={seen}")
    assert r.status_code == 409 and r.json()["error"]["code"] == "grant_changed", r.text
    assert any(p["id"] == replacement and p["active"] for p in _grants(first, uid, "compliance.manage"))
    with SessionLocal() as db:
        revoked = db.scalars(select(AuditEvent.entity_id).where(AuditEvent.action == "ops_permission_revoked",
                                                                AuditEvent.meta["user_id"].astext == uid)).all()
    assert revoked == [uuid.UUID(seen)]  # only the grant the second admin actually revoked


def test_revocation_needs_the_shown_grant_and_it_must_match():
    make_ops("r16b@ops.dev", "Payout Owner")
    uid = user_id("r16b@ops.dev")
    admin = admin_api()
    admin.ok("POST", f"{API}/admin/ops-users/{uid}/permissions", 201, json={"permission": "finance.manage"})
    gid = _grants(admin, uid, "finance.manage")[0]["id"]
    assert admin.c.request("DELETE", f"{API}/admin/ops-users/{uid}/permissions/finance.manage").status_code == 422
    # The grant id must belong to that user and permission.
    assert admin.c.request("DELETE", f"{API}/admin/ops-users/{uid}/permissions/talent.manage?grant_id={gid}").status_code == 404
    admin.ok("DELETE", f"{API}/admin/ops-users/{uid}/permissions/finance.manage?grant_id={gid}")
    assert not _grants(admin, uid, "finance.manage")[0]["active"]
