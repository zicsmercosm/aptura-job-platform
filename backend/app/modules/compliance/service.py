"""Acknowledgements (versioned, hashed) and support requests."""
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import get_locked
from app.core.errors import DomainError, conflict, not_found
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.compliance.models import Acknowledgement, SupportRequest
from app.modules.compliance.notices import NOTICES, policy_text, sha
from app.modules.notifications.service import notify, notify_ops

CATEGORIES = ("assessment_adjustment", "payment", "project", "technical", "data_request", "other")


def has_ack(db: Session, user_id: uuid.UUID, kind: str, version: str, subject_id: uuid.UUID | None = None) -> bool:
    stmt = select(Acknowledgement.id).where(Acknowledgement.user_id == user_id, Acknowledgement.kind == kind,
                                            Acknowledgement.version == version)
    stmt = stmt.where(Acknowledgement.subject_id == subject_id) if subject_id else stmt.where(Acknowledgement.subject_id.is_(None))
    return db.scalar(stmt) is not None


def acknowledge(db: Session, user: User, kind: str, version: str, text: str, subject_id: uuid.UUID | None = None) -> None:
    if has_ack(db, user.id, kind, version, subject_id):
        return
    try:
        with db.begin_nested():  # the row lives only inside the savepoint, so a duplicate leaves nothing pending
            db.add(Acknowledgement(user_id=user.id, kind=kind, version=version, subject_id=subject_id, text_sha256=sha(text),
                                   acknowledged_at=clock.now()))
            db.flush()
    except IntegrityError:
        pass  # a concurrent request recorded the same acknowledgement


def acknowledge_notice(db: Session, user: User, kind: str) -> None:
    n = NOTICES.get(kind)
    if n is None:
        raise not_found("Notice")
    acknowledge(db, user, kind, n["version"], n["text"])


def require_policy_acknowledgement(db: Session, user: User, version, acknowledge_now: bool) -> None:
    """A version with candidate rules (permitted tools, confidentiality, adjustments) can only be started once the
    candidate has acknowledged that exact version's rules."""
    text = policy_text(version.policy or {})
    if not text:
        return
    if has_ack(db, user.id, "assessment_policy", str(version.version), version.id):
        return
    if not acknowledge_now:
        from app.modules.compliance.policy import Finding

        err = conflict("acknowledgement_required", "Read and acknowledge the assessment rules before starting")
        err.findings = [Finding("acknowledgement_required", f"assessment:{version.id}", str(version.version), "blocked",
                                "The assessment rules for this version haven't been acknowledged",
                                "Read the rules and tick the acknowledgement to start", "acknowledge_policy").out()]
        raise err
    acknowledge(db, user, "assessment_policy", str(version.version), text, version.id)


def _support_project(db: Session, expert, raw) -> uuid.UUID | None:
    """The project a request is about: only one the expert belongs to (any membership status). Anything else is an
    unassigned request for the platform support owners, so an expert can't route a request into another project."""
    from app.modules.projects.models import ProjectMembership

    try:
        pid = uuid.UUID(str(raw)) if raw else None
    except ValueError:
        return None
    if pid is None:
        return None
    ok = db.scalar(select(ProjectMembership.id).where(ProjectMembership.project_id == pid,
                                                      ProjectMembership.expert_id == expert.id).limit(1))
    return pid if ok else None


def create_support_request(db: Session, expert, category: str, message: str, context: dict, actor: User) -> SupportRequest:
    if category not in CATEGORIES:
        raise DomainError("invalid_category", f"Category must be one of {', '.join(CATEGORIES)}", 422)
    ctx = dict(context or {})
    if "assessment_requirement_id" in ctx and "requirement_id" not in ctx:  # the support page's query-string name
        ctx["requirement_id"] = ctx.pop("assessment_requirement_id")
    allowed_ctx = {k: str(v)[:300] for k, v in ctx.items() if k in ("route", "project_id", "attempt_id", "requirement_id", "source")}
    r = SupportRequest(expert_id=expert.id, category=category, message=message.strip()[:4000], context=allowed_ctx, status="open",
                       project_id=_support_project(db, expert, ctx.get("project_id")))
    db.add(r)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="support_request", entity_id=r.id, expert_id=expert.id,
                 action="support_requested", meta={"category": category})
    notify_ops(db, "support_request", f"Support request: {category.replace('_', ' ')}", expert.full_name, "/ops/support",
               project_id=r.project_id)
    return r


def resolve_support_request(db: Session, request_id: uuid.UUID, resolution: str, actor: User) -> SupportRequest:
    from app.modules.experts.models import ExpertProfile

    r = get_locked(db, SupportRequest, request_id)  # a concurrent resolution waits, then sees 'resolved'
    if r is None:
        raise not_found("Support request")
    if r.status == "resolved":
        raise conflict("already_resolved", "This request is already resolved")
    r.status, r.resolution, r.resolved_by, r.resolved_at = "resolved", resolution.strip()[:4000], actor.id, clock.now()
    audit.record(db, actor_id=actor.id, entity_type="support_request", entity_id=r.id, expert_id=r.expert_id,
                 action="support_resolved")
    expert = db.get(ExpertProfile, r.expert_id)
    notify(db, expert.user_id, "support_resolved", "Support replied to your request", r.resolution[:200], "/expert/support")
    return r


def support_out(r: SupportRequest, expert_name: str | None = None) -> dict:
    return {"id": str(r.id), "category": r.category, "message": r.message, "status": r.status, "context": r.context,
            "resolution": r.resolution, "created_at": r.created_at.isoformat() if r.created_at else None,
            "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
            **({"expert_id": str(r.expert_id), "expert_name": expert_name} if expert_name is not None else {})}


# --- Project policies (versioned) ---------------------------------------------------------------------------------------

def save_project_policy(db: Session, project_id: uuid.UUID, rules: dict, declarations: list[dict], notes: str, actor: User,
                        applies_to: list[str] | None = None):
    """A new project policy version (the free-form editor). Earlier versions are kept; experts re-declare against the
    new one. Workflow scope: as given, else carried forward from the current version (a free-form edit never widens
    a policy to workflows it didn't cover). Template lineage is carried forward too: the new version is an edit of
    the current one, and the workspace keeps showing (and not re-recommending) the templates it started from."""
    from app.modules.compliance import policy as cp
    from app.modules.compliance.models import ProjectPolicy
    from app.modules.projects.models import Project

    if get_locked(db, Project, project_id) is None:  # serialises version numbers per project
        raise not_found("Project")
    current = cp.latest_project_policy(db, project_id)
    version = (current.version + 1) if current else 1
    cp.enforce(cp.validate_level("project", f"project:{project_id}", str(version), rules, declarations),
               message="This project policy can't be saved until the findings are fixed")
    if applies_to is not None:
        from app.modules.compliance.workspace import _workflows

        applies_to = _workflows(applies_to)
    elif current is not None and current.applies_to is not None:
        applies_to = list(current.applies_to)
    else:
        applies_to = list(cp.WORKFLOWS)
    pp = ProjectPolicy(project_id=project_id, version=version, rules=rules, declarations=declarations, notes=notes.strip(),
                       created_by=actor.id, published_at=clock.now(), applies_to=applies_to,
                       template_ids=list(current.template_ids or []) if current is not None else [])
    db.add(pp)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="project_policy", entity_id=pp.id, action="project_policy_versioned",
                 meta={"project_id": str(project_id), "version": version, "rules": rules, "applies_to": applies_to,
                       "declarations": [d["id"] for d in declarations]})
    return pp


def project_policy_out(pp) -> dict:
    return {"id": str(pp.id), "version": pp.version, "rules": pp.rules, "declarations": pp.declarations, "notes": pp.notes,
            "applies_to": list(pp.applies_to) if pp.applies_to is not None else None,
            "created_at": pp.created_at.isoformat() if pp.created_at else None}
