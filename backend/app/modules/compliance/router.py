import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import current_user, require_expert
from app.modules.access import resolve
from app.modules.access.scope import Scope, ops_scope, require_permission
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


Workflow = Literal["proposals", "assessments", "interviews", "onboarding", "staffing"]


class ProjectPolicyIn(BaseModel):
    rules: dict[str, Any] = Field(default_factory=dict)
    declarations: list[PolicyDeclarationIn] = Field(default_factory=list, max_length=cp.MAX_PROJECT_DECLARATIONS)
    notes: str = Field("", max_length=2000)
    applies_to: list[Workflow] | None = Field(default=None, min_length=1)  # None: keep the current version's workflows


class CheckIn(BaseModel):
    level: Literal["project", "assessment", "proposal"]
    project_id: uuid.UUID | None = None
    rules: dict[str, Any] = Field(default_factory=dict)
    declarations: list[PolicyDeclarationIn] = Field(default_factory=list, max_length=cp.MAX_PROJECT_DECLARATIONS)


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
    """Advanced editor (free-form rules and declarations): compliance owners only. Project ops build their policy from
    approved templates in the workspace below; anything else is a custom request."""
    resolve.project(db, scope, project_id, lock=True)
    scope.require("compliance.manage")
    pp = service.save_project_policy(db, project_id, body.rules, [d.model_dump() for d in body.declarations], body.notes, scope.user,
                                     list(body.applies_to) if body.applies_to is not None else None)
    db.commit()
    return service.project_policy_out(pp)


@router.post("/ops/compliance/check")
def dry_run(body: CheckIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Builder preview: the same validation that runs on save and publication, without saving anything."""
    if body.project_id is not None:
        resolve.project(db, scope, body.project_id)
    # A form or assessment inherits the project rules only where the project policy applies to that workflow.
    wf = {"proposal": "proposals", "assessment": "assessments"}.get(body.level)
    pp = cp.current_project_policy(db, body.project_id, wf) if wf else None
    return cp.validate_level(body.level, f"{body.level}:preview", "preview", body.rules, [d.model_dump() for d in body.declarations],
                             parent=pp.rules if pp else None,
                             parent_declaration_ids={d["id"] for d in (pp.declarations if pp else [])}).out()


@router.get("/ops/integrations")
def integrations(_: Scope = Depends(ops_scope)):
    from app.integrations.external import integration_status

    return integration_status()


# --- Project compliance workspace (tiers: platform, templates, project configuration, custom requests) -------------



class TemplateIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    title: str = Field(min_length=3, max_length=160)
    summary: str = Field(min_length=10, max_length=400)
    explanation: str = Field("", max_length=2000)
    rules: dict[str, Any] = Field(default_factory=dict)
    declarations: list[PolicyDeclarationIn] = Field(default_factory=list, max_length=5)
    applies_to: list[Workflow] = Field(min_length=1)
    recommended_for: list[str] = Field(default_factory=list, max_length=20)


class TemplateStatusIn(BaseModel):
    status: Literal["approved", "retired"]


class DraftIn(BaseModel):
    template_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    applies_to: list[Workflow] = Field(min_length=1)
    notes: str = Field("", max_length=2000)


class PolicyRequestIn(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    rationale: str = Field(min_length=10, max_length=4000)
    rules: dict[str, Any] = Field(default_factory=dict)
    declarations: list[PolicyDeclarationIn] = Field(default_factory=list, max_length=5)
    applies_to: list[Workflow] = Field(min_length=1)
    ai_drafted: bool = False  # wording came from the assistant: it is reviewed like any other request


class ReviewIn(BaseModel):
    approve: bool
    note: str = Field(min_length=3, max_length=2000)


@router.get("/ops/projects/{project_id}/compliance")
def compliance_workspace(project_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.modules.compliance import workspace

    p = resolve.project(db, scope, project_id)
    out = workspace.workspace(db, p, scope.has("compliance.manage"))
    db.commit()  # default templates, inserted once
    return out


@router.put("/ops/projects/{project_id}/compliance/draft")
def save_draft(project_id: uuid.UUID, body: DraftIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.modules.compliance import workspace

    p = resolve.project(db, scope, project_id, lock=True)  # one active draft per project, even for concurrent first saves
    workspace.ensure_defaults(db)
    d = workspace.save_draft(db, p, scope.user, body.template_ids, list(body.applies_to), body.notes)
    out = {"id": str(d.id), "preview": workspace.preview(db, p, d)}
    db.commit()
    return out


class PublishIn(BaseModel):
    revision: str | None = Field(default=None, max_length=64)  # the preview's revision: publish only what was previewed


@router.post("/ops/projects/{project_id}/compliance/draft/{draft_id}/publish", status_code=201)
def publish_draft(project_id: uuid.UUID, draft_id: uuid.UUID, body: PublishIn | None = None, scope: Scope = Depends(ops_scope),
                  db: Session = Depends(get_db)):
    from app.modules.compliance import workspace

    p = resolve.project(db, scope, project_id)
    pp = workspace.publish(db, p, draft_id, scope.user, body.revision if body else None)
    db.commit()
    return service.project_policy_out(pp) | {"applies_to": pp.applies_to}


@router.post("/ops/projects/{project_id}/compliance/draft/{draft_id}/discard")
def discard_draft(project_id: uuid.UUID, draft_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.modules.compliance import workspace

    p = resolve.project(db, scope, project_id)
    workspace.discard(db, p, draft_id, scope.user)
    db.commit()
    return {"status": "discarded"}


@router.post("/ops/projects/{project_id}/compliance/requests", status_code=201)
def request_custom(project_id: uuid.UUID, body: PolicyRequestIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.modules.compliance import workspace

    p = resolve.project(db, scope, project_id)
    r = workspace.create_request(db, p, scope.user, title=body.title, rationale=body.rationale, rules=body.rules,
                                 declarations=[d.model_dump() for d in body.declarations],
                                 applies_to=list(body.applies_to), ai_drafted=body.ai_drafted)
    db.commit()
    return workspace.request_out(r)


@router.post("/ops/projects/{project_id}/compliance/requests/{request_id}/withdraw")
def withdraw_custom(project_id: uuid.UUID, request_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.modules.compliance import workspace

    p = resolve.project(db, scope, project_id)
    r = workspace.withdraw_request(db, p, request_id, scope.user)
    db.commit()
    return workspace.request_out(r)


@router.get("/ops/compliance/review")
def review_queue(scope: Scope = Depends(require_permission("compliance.manage")), db: Session = Depends(get_db)):
    from app.modules.compliance import workspace

    out = workspace.review_queue(db)
    db.commit()
    return out


@router.post("/ops/compliance/requests/{request_id}/review")
def review_custom(request_id: uuid.UUID, body: ReviewIn, scope: Scope = Depends(require_permission("compliance.manage")),
                  db: Session = Depends(get_db)):
    from app.modules.compliance import workspace

    r = workspace.review_request(db, request_id, body.approve, body.note, scope.user)
    db.commit()
    return workspace.request_out(r)


@router.post("/ops/compliance/templates", status_code=201)
def create_template(body: TemplateIn, scope: Scope = Depends(require_permission("compliance.manage")), db: Session = Depends(get_db)):
    from app.modules.compliance import workspace

    t = workspace.save_template(db, scope.user, key=body.key, title=body.title, summary=body.summary,
                                explanation=body.explanation, rules=body.rules,
                                declarations=[d.model_dump() for d in body.declarations],
                                applies_to=list(body.applies_to), recommended_for=body.recommended_for)
    db.commit()
    return workspace.template_out(t)


@router.post("/ops/compliance/templates/{template_id}/status")
def template_status(template_id: uuid.UUID, body: TemplateStatusIn,
                    scope: Scope = Depends(require_permission("compliance.manage")), db: Session = Depends(get_db)):
    from app.modules.compliance import workspace

    t = workspace.set_template_status(db, template_id, body.status, scope.user)
    db.commit()
    return workspace.template_out(t)
