import uuid

from fastapi import APIRouter, Depends, Request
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


def _custom_weights(request: Request) -> dict | None:
    from app.core.errors import DomainError
    from app.modules.intelligence.matching import WEIGHTS

    out = {}
    for k in WEIGHTS:
        raw = request.query_params.get(f"w_{k}")
        if raw is not None:
            try:
                out[k] = int(raw)
            except ValueError:
                raise DomainError("invalid_weights", f"w_{k} must be a whole number", 422) from None
    return out or None


def _result_out(r, avail) -> dict:
    return {**{k: v for k, v in r.__dict__.items() if k != "reasons"}, "expert_id": str(r.expert_id),
            "reasons": [x.__dict__ for x in r.reasons], "availability": avail}


@router.get("/ops/projects/{project_id}/matches")
def matches(project_id: uuid.UUID, request: Request, preset: str | None = None, sort: str = "fit", order: str = "desc",
            page: int = 1, page_size: int = 50, min_coverage: float = 0.0, min_fit: float | None = None,
            eligibility: str | None = None, ready_only: bool = False, skills: str | None = None,
            min_spare_hours: float | None = None, min_spare_tasks: int | None = None, availability_confirmed: bool = False, qualified: bool = False,
            hide_low_evidence: bool = False, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Deterministic ranking with presets or validated custom weights (w_<feature>=0..100), filters, sorting and
    pagination. Unknown features stay unknown (never zero); mandatory requirements remain guards."""
    from app.modules.intelligence.matching import LABELS, PRESETS, Filters, rank_page

    p = resolve.project(db, scope, project_id)
    f = Filters(eligibility=tuple(x for x in (eligibility or "").split(",") if x), ready_only=ready_only,
                min_fit=min_fit, min_coverage=min_coverage, skills=tuple(x.strip() for x in (skills or "").split(",") if x.strip()),
                min_spare_hours=min_spare_hours, min_spare_tasks=min_spare_tasks, availability_confirmed=availability_confirmed, qualified=qualified,
                hide_low_evidence=hide_low_evidence)
    out = rank_page(db, p, preset=preset, weights=_custom_weights(request), filters=f, sort=sort,
                    descending=order != "asc", page=page, page_size=page_size)
    return {
        "policy_version": POLICY_VERSION,
        "preset": out["preset"], "weights": out["weights"], "labels": LABELS,
        "presets": {k: {"label": v["label"], "description": v["description"], "weights": v["weights"]} for k, v in PRESETS.items()},
        "total": out["total"], "page": out["page"], "page_size": out["page_size"], "pages": out["pages"],
        "week_start": out["week_start"],
        "pay_basis": p.pay_basis or "hour", "task_minutes": {"min": p.task_minutes[0], "max": p.task_minutes[1]} if p.task_minutes else None,
        "embedding_model": p.embedding_model,
        "embedding_space": get_embedder().space_id,
        # False when the project vector is missing, from another embedding space or older than the project text:
        # semantic similarity is then left out of the domain feature rather than computed from stale data.
        "embedding_current": current_project_vector(p) is not None,
        "results": [_result_out(r, a) for r, a in out["results"]],
    }


@router.get("/ops/projects/{project_id}/compare")
def compare_experts(project_id: uuid.UUID, request: Request, expert_ids: str, preset: str | None = None,
                    scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.core.errors import DomainError
    from app.modules.intelligence.matching import compare

    p = resolve.project(db, scope, project_id)
    try:
        ids = [uuid.UUID(x) for x in expert_ids.split(",") if x.strip()]
    except ValueError:
        raise DomainError("invalid_comparison", "expert_ids must be a comma-separated list of ids", 422) from None
    return compare(db, p, ids, preset, _custom_weights(request))


@router.post("/ops/projects/{project_id}/invitations", response_model=MembershipOut, status_code=201)
def invite(project_id: uuid.UUID, body: InviteIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    user = scope.user
    p = resolve.project(db, scope, project_id)
    snapshot = next(({"policy_version": POLICY_VERSION, "fit": r.fit, "coverage": r.coverage, "features": r.features}
                     for r in rank(db, p, limit=None) if r.expert_id == body.expert_id), None)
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


def _declaration_workflows(m) -> tuple[str, ...]:
    """Team members also confirm declarations of a policy that covers staffing offers (they can do it here ahead of
    an offer, or with the acceptance); someone still joining confirms what joining asks."""
    return ("onboarding", "staffing") if m.status == "assigned" else ("onboarding",)


@router.get("/me/memberships/{membership_id}/declarations")
def membership_declarations(membership_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    """The project declarations at the current project policy version, and which are still to be made."""
    from app.modules.compliance import policy as cp

    m = service.own_membership(db, experts.profile_for_user(db, user), membership_id)
    required = cp.project_declarations(db, m.project_id, _declaration_workflows(m))
    missing = {d.key for d in cp.declared(db, "membership", m.id, required)}
    return [d.out() | {"declared": d.key not in missing} for d in required]


@router.post("/me/memberships/{membership_id}/declarations")
def make_declarations(membership_id: uuid.UUID, body: dict, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    """Re-declare after a project policy change (new version)."""
    from app.modules.compliance import policy as cp

    m = service.own_membership(db, experts.profile_for_user(db, user), membership_id)
    required = cp.project_declarations(db, m.project_id, _declaration_workflows(m))
    outstanding = cp.declared(db, "membership", m.id, required)
    cp.enforce(cp.Decision(cp.missing_declarations(outstanding, body.get("declarations") or [])))
    cp.record_declarations(db, user.id, "membership", m.id, outstanding)
    db.commit()
    return [d.out() | {"declared": True} for d in required]
