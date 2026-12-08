"""Granting and revoking project access and delegated permissions (admin only), with audit records."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import DomainError, conflict, not_found
from app.modules.access.models import OpsPermission, OpsProjectAssignment
from app.modules.access.scope import PERMISSIONS
from app.modules.audit import service as audit
from app.modules.auth.models import User, UserRole


def _ops_user(db: Session, user_id: uuid.UUID) -> User:
    u = db.get(User, user_id)
    if u is None or not u.has_role("ops", "admin"):
        raise not_found("Operations user")
    return u


def assign(db: Session, user_id: uuid.UUID, project_id: uuid.UUID, actor: User, note: str = "",
           reason: str = "granted") -> OpsProjectAssignment:
    from app.modules.projects.models import Project

    u = _ops_user(db, user_id)
    if db.get(Project, project_id) is None:
        raise not_found("Project")
    existing = active_assignment(db, u.id, project_id)
    if existing is not None:
        raise conflict("already_assigned", f"{u.full_name} already manages this project")
    a = OpsProjectAssignment(user_id=u.id, project_id=project_id, granted_by=actor.id, granted_at=clock.now(),
                             note=note.strip()[:1000])
    try:
        with db.begin_nested():
            db.add(a)
            db.flush()
    except IntegrityError:
        raise conflict("already_assigned", f"{u.full_name} already manages this project") from None
    audit.record(db, actor_id=actor.id, entity_type="ops_assignment", entity_id=a.id, action="ops_project_access_granted",
                 project_id=project_id, meta={"user_id": str(u.id), "how": reason})
    return a


def active_assignment(db: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> OpsProjectAssignment | None:
    return db.scalar(select(OpsProjectAssignment).where(
        OpsProjectAssignment.user_id == user_id, OpsProjectAssignment.project_id == project_id,
        OpsProjectAssignment.revoked_at.is_(None)))


def revoke(db: Session, assignment_id: uuid.UUID, actor: User, reason: str) -> OpsProjectAssignment:
    a = db.get(OpsProjectAssignment, assignment_id, with_for_update=True)
    if a is None:
        raise not_found("Assignment")
    if a.revoked_at is not None:
        raise conflict("already_revoked", "This access was already revoked")
    if len(reason.strip()) < 3:
        raise DomainError("reason_required", "Give a reason for revoking access", 422)
    a.revoked_at, a.revoked_by, a.revoke_reason = clock.now(), actor.id, reason.strip()[:1000]
    audit.record(db, actor_id=actor.id, entity_type="ops_assignment", entity_id=a.id, action="ops_project_access_revoked",
                 project_id=a.project_id, reason=a.revoke_reason, meta={"user_id": str(a.user_id)})
    return a


def grant_permission(db: Session, user_id: uuid.UUID, permission: str, actor: User) -> OpsPermission:
    if permission not in PERMISSIONS:
        raise DomainError("unknown_permission", f"Unknown permission. Use one of: {', '.join(PERMISSIONS)}", 422)
    u = _ops_user(db, user_id)
    if db.scalar(select(OpsPermission.id).where(OpsPermission.user_id == u.id, OpsPermission.permission == permission,
                                                OpsPermission.revoked_at.is_(None))):
        raise conflict("already_granted", "This permission is already granted")
    p = OpsPermission(user_id=u.id, permission=permission, granted_by=actor.id, granted_at=clock.now())
    try:
        with db.begin_nested():
            db.add(p)
            db.flush()
    except IntegrityError:
        raise conflict("already_granted", "This permission is already granted") from None
    audit.record(db, actor_id=actor.id, entity_type="ops_permission", entity_id=p.id, action="ops_permission_granted",
                 meta={"user_id": str(u.id), "permission": permission})
    return p


def revoke_permission(db: Session, user_id: uuid.UUID, permission: str, actor: User,
                      grant_id: uuid.UUID) -> OpsPermission:
    """Revoke the grant the admin saw (grant_id), never a newer one: if another admin revoked and re-granted the
    permission since the page loaded, the stale toggle is refused (409 grant_changed) instead of revoking the
    replacement grant."""
    p = db.get(OpsPermission, grant_id, with_for_update=True)
    if p is None or p.user_id != user_id or p.permission != permission:
        raise not_found("Permission")
    if p.revoked_at is not None:
        raise conflict("grant_changed", "This permission changed since the page loaded. Reload and try again")
    p.revoked_at, p.revoked_by = clock.now(), actor.id
    audit.record(db, actor_id=actor.id, entity_type="ops_permission", entity_id=p.id, action="ops_permission_revoked",
                 meta={"user_id": str(user_id), "permission": permission})
    return p


def assignment_out(db: Session, a: OpsProjectAssignment, names: dict | None = None) -> dict:
    from app.modules.projects.models import Project

    names = names if names is not None else {}
    p = db.get(Project, a.project_id)
    return {"id": str(a.id), "user_id": str(a.user_id), "project_id": str(a.project_id),
            "project_name": p.name if p else None, "role": a.role, "note": a.note,
            "granted_at": a.granted_at.isoformat(), "granted_by": names.get(a.granted_by),
            "revoked_at": a.revoked_at.isoformat() if a.revoked_at else None, "revoked_by": names.get(a.revoked_by),
            "revoke_reason": a.revoke_reason, "active": a.revoked_at is None}


def ops_users(db: Session) -> list[dict]:
    """Every ops/admin user with active and historical assignments and delegated permissions (admin view)."""
    ids = set(db.scalars(select(UserRole.user_id).where(UserRole.role.in_(("ops", "admin")))))
    users = db.scalars(select(User).where(User.id.in_(ids)).order_by(User.full_name)).all() if ids else []
    names = dict(db.execute(select(User.id, User.full_name)).all())
    out = []
    for u in users:
        rows = db.scalars(select(OpsProjectAssignment).where(OpsProjectAssignment.user_id == u.id)
                          .order_by(OpsProjectAssignment.granted_at.desc())).all()
        perms = db.scalars(select(OpsPermission).where(OpsPermission.user_id == u.id)
                           .order_by(OpsPermission.granted_at.desc())).all()
        out.append({"id": str(u.id), "full_name": u.full_name, "email": u.email, "roles": u.role_names,
                    "is_admin": u.has_role("admin"),
                    "assignments": [assignment_out(db, a, names) for a in rows],
                    "permissions": [{"id": str(p.id), "permission": p.permission, "granted_at": p.granted_at.isoformat(),
                                     "granted_by": names.get(p.granted_by),
                                     "revoked_at": p.revoked_at.isoformat() if p.revoked_at else None,
                                     "active": p.revoked_at is None} for p in perms]})
    return out
