import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import current_user, require_expert
from app.modules.access import resolve
from app.modules.access.scope import Scope, ops_scope
from app.modules.auth.models import User
from app.modules.compliance import policy as cp
from app.modules.compliance import service
from app.modules.compliance.models import SupportRequest
from app.modules.compliance.notices import NOTICES
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile

router = APIRouter(prefix="/api/v1", tags=["compliance"])


class SupportIn(BaseModel):
    category: str
    message: str = Field(min_length=5, max_length=4000)
    context: dict = Field(default_factory=dict)


class ResolveIn(BaseModel):
    resolution: str = Field(min_length=2, max_length=4000)


@router.get("/notices")
def notices():
    return NOTICES


@router.get("/me/acknowledgements")
def my_acknowledgements(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {k: service.has_ack(db, user.id, k, n["version"]) for k, n in NOTICES.items()}


@router.post("/me/acknowledgements/{kind}", status_code=201)
def acknowledge(kind: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.acknowledge_notice(db, user, kind)
    db.commit()
    return {"kind": kind, "version": NOTICES[kind]["version"], "acknowledged": True}


@router.get("/me/support-requests")
def my_requests(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = experts.profile_for_user(db, user)
    rows = db.scalars(select(SupportRequest).where(SupportRequest.expert_id == e.id).order_by(SupportRequest.created_at.desc())).all()
    return [service.support_out(r) for r in rows]


@router.post("/me/support-requests", status_code=201)
def create_request(body: SupportIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    r = service.create_support_request(db, experts.profile_for_user(db, user), body.category, body.message, body.context, user)
    db.commit()
    return service.support_out(r)


@router.get("/ops/support-requests")
def ops_requests(status: str | None = "open", scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Project support requests go to that project's ops; unassigned ones to talent.manage holders (and admins)."""
    stmt = (select(SupportRequest, ExpertProfile.full_name).join(ExpertProfile, ExpertProfile.id == SupportRequest.expert_id)
            .where(scope.where_or_platform(SupportRequest.project_id, "talent.manage")))
    if status:
        stmt = stmt.where(SupportRequest.status == status)
    return [service.support_out(r, name) for r, name in db.execute(stmt.order_by(SupportRequest.created_at)).all()]


@router.post("/ops/support-requests/{request_id}/resolve")
def resolve_request(request_id: uuid.UUID, body: ResolveIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.by_project_column(db, scope, SupportRequest, request_id, "Support request", "talent.manage")
    r = service.resolve_support_request(db, request_id, body.resolution, scope.user)
    db.commit()
    return service.support_out(r)


# --- Shared compliance policies --------------------------------------------------------------------------------------

class PolicyDeclarationIn(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    text: str = Field(min_length=10, max_length=500)


class ProjectPolicyIn(BaseModel):
    rules: dict[str, Any] = Field(default_factory=dict)
    declarations: list[PolicyDeclarationIn] = Field(default_factory=list, max_length=5)
    notes: str = Field("", max_length=2000)


class CheckIn(BaseModel):
    level: Literal["project", "assessment", "proposal"]
    project_id: uuid.UUID | None = None
    rules: dict[str, Any] = Field(default_factory=dict)
    declarations: list[PolicyDeclarationIn] = Field(default_factory=list, max_length=5)


@router.get("/compliance/policies")
def platform_policies(_: User = Depends(current_user)):
    return {"levels": list(cp.LEVELS), "outcomes": list(cp.OUTCOMES), "rules": cp.RULE_LABELS, "platform": cp.platform_out()}


@router.get("/ops/projects/{project_id}/policy")
def project_policy(project_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.project(db, scope, project_id)
    from app.modules.compliance.models import ProjectPolicy

    rows = db.scalars(select(ProjectPolicy).where(ProjectPolicy.project_id == project_id).order_by(ProjectPolicy.version.desc())).all()
    current = rows[0] if rows else None
    return {"current": service.project_policy_out(current) if current else None,
            "history": [service.project_policy_out(r) for r in rows],
            "effective_rules": cp.effective_rules(current.rules if current else None),
            "declarations": [d.out() for d in cp.project_declarations(db, project_id)]}


@router.post("/ops/projects/{project_id}/policy", status_code=201)
def save_project_policy(project_id: uuid.UUID, body: ProjectPolicyIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.project(db, scope, project_id, lock=True)
    pp = service.save_project_policy(db, project_id, body.rules, [d.model_dump() for d in body.declarations], body.notes, scope.user)
    db.commit()
    return service.project_policy_out(pp)


@router.post("/ops/compliance/check")
def dry_run(body: CheckIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Builder preview: the same validation that runs on save and publication, without saving anything."""
    if body.project_id is not None:
        resolve.project(db, scope, body.project_id)
    pp = cp.current_project_policy(db, body.project_id) if body.level != "project" else None
    return cp.validate_level(body.level, f"{body.level}:preview", "preview", body.rules, [d.model_dump() for d in body.declarations],
                             parent=pp.rules if pp else None,
                             parent_declaration_ids={d["id"] for d in (pp.declarations if pp else [])}).out()


@router.get("/ops/integrations")
def integrations(_: Scope = Depends(ops_scope)):
    from app.integrations.external import integration_status

    return integration_status()
