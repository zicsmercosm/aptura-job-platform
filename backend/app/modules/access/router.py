import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import false, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import require_ops
from app.modules.access import service
from app.modules.access.scope import PERMISSIONS, Scope, load_scope, require_admin_scope
from app.modules.auth.models import User

router = APIRouter(prefix="/api/v1", tags=["access"])


class AssignIn(BaseModel):
    project_id: uuid.UUID
    note: str = Field("", max_length=1000)


class RevokeIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class PermissionIn(BaseModel):
    permission: str = Field(max_length=48)


@router.get("/ops/scope")
def my_scope(user: User = Depends(require_ops), db: Session = Depends(get_db)):
    """The projects this user may select in the switcher. Read without the scope header, so a stale selection in
    the browser can always be replaced."""
    from app.modules.projects.models import Project

    s = load_scope(db, user)
    stmt = select(Project).order_by(Project.name)
    if not s.is_admin:
        stmt = stmt.where(Project.id.in_(s.assigned)) if s.assigned else stmt.where(false())
    projects = db.scalars(stmt).unique().all()
    return {
        "is_admin": s.is_admin,
        "permissions": sorted(PERMISSIONS) if s.is_admin else sorted(s.permissions),
        "permission_labels": PERMISSIONS,
        "can_select_all": s.is_admin,
        "can_select_platform": s.has_platform_access,
        "projects": [{"id": str(p.id), "name": p.name, "status": p.status,
                      "client": p.client.name if p.client else None} for p in projects],
    }


@router.get("/admin/ops-users")
def ops_users(_: Scope = Depends(require_admin_scope), db: Session = Depends(get_db)):
    return {"users": service.ops_users(db), "permissions": PERMISSIONS}


@router.post("/admin/ops-users/{user_id}/assignments", status_code=201)
def grant(user_id: uuid.UUID, body: AssignIn, scope: Scope = Depends(require_admin_scope), db: Session = Depends(get_db)):
    a = service.assign(db, user_id, body.project_id, scope.user, body.note)
    db.commit()
    return service.assignment_out(db, a)


@router.post("/admin/ops-assignments/{assignment_id}/revoke")
def revoke(assignment_id: uuid.UUID, body: RevokeIn, scope: Scope = Depends(require_admin_scope), db: Session = Depends(get_db)):
    a = service.revoke(db, assignment_id, scope.user, body.reason)
    db.commit()
    return service.assignment_out(db, a)


@router.post("/admin/ops-users/{user_id}/permissions", status_code=201)
def grant_permission(user_id: uuid.UUID, body: PermissionIn, scope: Scope = Depends(require_admin_scope),
                     db: Session = Depends(get_db)):
    service.grant_permission(db, user_id, body.permission, scope.user)
    db.commit()
    return {"user_id": str(user_id), "permission": body.permission, "active": True}


@router.delete("/admin/ops-users/{user_id}/permissions/{permission}")
def revoke_permission(user_id: uuid.UUID, permission: str, grant_id: uuid.UUID,
                      scope: Scope = Depends(require_admin_scope), db: Session = Depends(get_db)):
    """grant_id (query) is the grant shown on the admin's page; a different current grant is refused."""
    service.revoke_permission(db, user_id, permission, scope.user, grant_id)
    db.commit()
    return {"user_id": str(user_id), "permission": permission, "active": False}
