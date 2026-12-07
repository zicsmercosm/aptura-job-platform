import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import DomainError, not_found
from app.core.security import require_expert
from app.modules.access import resolve
from app.modules.access import service as access
from app.modules.access.scope import Scope, ops_scope, require_permission
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.integrations.ai import get_embedder
from app.modules.intelligence.matching import POLICY_VERSION, WEIGHTS, current_project_vector, rank
from app.modules.projects import service
from app.modules.projects.models import Project, ProjectMembership
from app.modules.projects.schemas import AssignIn, EndIn, InviteIn, MembershipOut, ProjectIn, ProjectOut

router = APIRouter(prefix="/api/v1", tags=["projects"])


class StatusIn(BaseModel):
    status: str


@router.get("/ops/projects", response_model=list[ProjectOut])
def list_projects(scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Projects in the current view: an ops user's assigned projects (or the one selected), every project for an admin
    in the All projects view. An ops user with no assignments gets an empty list, never the whole platform."""
    stmt = select(Project).where(scope.where(Project.id)).order_by(Project.created_at.desc())
    return [service.to_project_out(db, p) for p in db.scalars(stmt).unique()]


@router.post("/ops/projects", response_model=ProjectOut, status_code=201)
def create(body: ProjectIn, scope: Scope = Depends(require_permission("projects.create")), db: Session = Depends(get_db)):
    p = service.create_project(db, body, scope.user)
    if not scope.is_admin:
        # The creator manages what they created (an explicit, audited assignment), nothing else.
        access.assign(db, scope.user.id, p.id, scope.user, "Created this project", reason="creator")
    db.commit()
    return service.to_project_out(db, p)


@router.get("/ops/projects/{project_id}", response_model=ProjectOut)
def detail(project_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    return service.to_project_out(db, resolve.project(db, scope, project_id), with_members=True)


@router.put("/ops/projects/{project_id}", response_model=ProjectOut)
def update(project_id: uuid.UUID, body: ProjectIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    p = service.update_project(db, resolve.project(db, scope, project_id), body, scope.user)
    db.commit()
    return service.to_project_out(db, p, with_members=True)


@router.post("/ops/projects/{project_id}/status", response_model=ProjectOut)
def set_status(project_id: uuid.UUID, body: StatusIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    p = service.set_project_status(db, resolve.project(db, scope, project_id), body.status, scope.user)
    db.commit()
    return service.to_project_out(db, p, with_members=True)


@router.get("/ops/projects/{project_id}/ops-team")
def ops_team(project_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Who manages this project (names only); admins manage assignments on the Team access page."""
    from app.modules.access.models import OpsProjectAssignment

    resolve.project(db, scope, project_id)
    rows = db.execute(select(OpsProjectAssignment, User.full_name).join(User, User.id == OpsProjectAssignment.user_id)
                      .where(OpsProjectAssignment.project_id == project_id, OpsProjectAssignment.revoked_at.is_(None))
                      .order_by(User.full_name)).all()
    return [{"user_id": str(a.user_id), "name": n, "since": a.granted_at.isoformat()} for a, n in rows]


@router.get("/ops/projects/{project_id}/matches")
def matches(project_id: uuid.UUID, min_coverage: float = 0.0, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    p = resolve.project(db, scope, project_id)
    results = rank(db, p, min_coverage=min_coverage)
    return {
        "policy_version": POLICY_VERSION,
        "weights": WEIGHTS,
        "embedding_model": p.embedding_model,
        "embedding_space": get_embedder().space_id,
        # False when the project vector is missing, from another embedding space or older than the project text:
        # semantic similarity is then left out of the domain feature rather than computed from stale data.
        "embedding_current": current_project_vector(p) is not None,
        "results": [
            {**{k: v for k, v in r.__dict__.items() if k != "reasons"}, "expert_id": str(r.expert_id),
             "reasons": [x.__dict__ for x in r.reasons]}
            for r in results
        ],
    }


@router.post("/ops/projects/{project_id}/invitations", response_model=MembershipOut, status_code=201)
def invite(project_id: uuid.UUID, body: InviteIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    user = scope.user
    p = resolve.project(db, scope, project_id)
    snapshot = next(({"policy_version": POLICY_VERSION, "fit": r.fit, "coverage": r.coverage, "features": r.features}
                     for r in rank(db, p) if r.expert_id == body.expert_id), None)
    m = service.invite(db, p, body, user, snapshot)
    db.commit()
    return service.to_membership_out(db, m)


@router.post("/ops/memberships/{membership_id}/assign", response_model=MembershipOut)
def assign(membership_id: uuid.UUID, body: AssignIn | None = None, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.membership(db, scope, membership_id)
    m = service.assign(db, membership_id, scope.user, body.override if body else None)
    db.commit()
    return service.to_membership_out(db, m)


@router.post("/ops/memberships/{membership_id}/end", response_model=MembershipOut)
def end(membership_id: uuid.UUID, body: EndIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.membership(db, scope, membership_id)
    m = service.end_membership(db, membership_id, body.action, body.reason, body.rating, scope.user)
    db.commit()
    return service.to_membership_out(db, m)


@router.get("/me/projects", response_model=list[MembershipOut])
def my_projects(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    p = experts.profile_for_user(db, user)
    rows = db.scalars(select(ProjectMembership).where(ProjectMembership.expert_id == p.id).order_by(ProjectMembership.created_at.desc())).all()
    out = []
    for m in rows:
        mo = service.to_membership_out(db, m, include_blockers=False)
        out.append(mo)
    return out


@router.post("/me/invitations/{membership_id}/respond", response_model=MembershipOut)
def respond(membership_id: uuid.UUID, body: dict, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    if "accept" not in body:
        raise not_found("Decision")
    decl = body.get("declarations") or []
    if not isinstance(decl, list) or not all(isinstance(x, str) for x in decl):
        raise DomainError("invalid_declarations", "declarations must be a list of declaration keys", 422)
    m = service.respond(db, experts.profile_for_user(db, user), membership_id, bool(body["accept"]), user, decl)
    db.commit()
    return service.to_membership_out(db, m, include_blockers=False)


@router.get("/me/memberships/{membership_id}/declarations")
def membership_declarations(membership_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    """The project declarations at the current project policy version, and which are still to be made."""
    from app.modules.compliance import policy as cp

    m = service.own_membership(db, experts.profile_for_user(db, user), membership_id)
    required = cp.project_declarations(db, m.project_id)
    missing = {d.key for d in cp.declared(db, "membership", m.id, required)}
    return [d.out() | {"declared": d.key not in missing} for d in required]


@router.post("/me/memberships/{membership_id}/declarations")
def make_declarations(membership_id: uuid.UUID, body: dict, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    """Re-declare after a project policy change (new version)."""
    from app.modules.compliance import policy as cp

    m = service.own_membership(db, experts.profile_for_user(db, user), membership_id)
    required = cp.project_declarations(db, m.project_id)
    outstanding = cp.declared(db, "membership", m.id, required)
    cp.enforce(cp.Decision(cp.missing_declarations(outstanding, body.get("declarations") or [])))
    cp.record_declarations(db, user.id, "membership", m.id, outstanding)
    db.commit()
    return [d.out() | {"declared": True} for d in required]
