import uuid
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import DomainError, not_found
from app.integrations.storage import get_storage
from app.modules.assessments.files import check_upload, safe_filename
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.hub.models import KINDS, ProjectResource
from app.modules.notifications.service import notify
from app.modules.projects.models import Project, ProjectMembership

TEAM = ("assigned",)
INVITEES = ("invited", "requirements_pending", "ready", "assigned")
DOC_TYPES = ("pdf", "docx", "xlsx", "pptx", "csv", "txt", "md")


def _https(url: str | None) -> str | None:
    if not url:
        return None
    u = urlparse(url.strip())
    if u.scheme != "https" or not u.netloc:
        raise DomainError("invalid_url", "Links must be full https:// URLs", 422)
    return url.strip()


def membership(db: Session, project_id: uuid.UUID, expert_id: uuid.UUID) -> ProjectMembership | None:
    return db.scalar(select(ProjectMembership).where(ProjectMembership.project_id == project_id,
                                                     ProjectMembership.expert_id == expert_id,
                                                     ProjectMembership.status.in_(INVITEES)))


def audiences_for(m: ProjectMembership | None) -> tuple[str, ...]:
    if m is None:
        return ()
    return ("team", "invitees") if m.status in TEAM else ("invitees",)


def visible_resources(db: Session, project_id: uuid.UUID, expert_id: uuid.UUID) -> list[ProjectResource]:
    """Only through a live membership of this project; never by guessing a project id."""
    aud = audiences_for(membership(db, project_id, expert_id))
    if not aud:
        raise not_found("Project")
    return list(db.scalars(select(ProjectResource).where(
        ProjectResource.project_id == project_id, ProjectResource.published.is_(True), ProjectResource.audience.in_(aud))
        .order_by(ProjectResource.pinned.desc(), ProjectResource.position, ProjectResource.created_at)).all())


def upsert(db: Session, project: Project, body: dict, actor: User, resource: ProjectResource | None = None) -> ProjectResource:
    kind = body["kind"]
    if kind not in KINDS:
        raise DomainError("invalid_kind", "Unknown resource type", 422)
    url = _https(body.get("url"))
    if kind in ("video", "external_workspace") and not url:
        raise DomainError("url_required", "Add the https link", 422)
    new = resource is None
    was_published = bool(resource and resource.published)
    r = resource or ProjectResource(project_id=project.id, created_by=actor.id)
    r.kind, r.title, r.body, r.url = kind, body["title"].strip(), body.get("body", ""), url
    r.audience = body.get("audience", "team")
    r.position, r.published, r.pinned = body.get("position", 0), body.get("published", True), body.get("pinned", False)
    if new:
        db.add(r)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="project_resource", entity_id=r.id,
                 action="hub_resource_created" if new else "hub_resource_updated", meta={"project_id": str(project.id), "kind": kind})
    if kind == "announcement" and r.published and (new or not was_published):  # created live, or a draft published now
        statuses = TEAM if r.audience == "team" else INVITEES
        for m in db.scalars(select(ProjectMembership).where(ProjectMembership.project_id == project.id,
                                                            ProjectMembership.status.in_(statuses))).all():
            from app.modules.experts.models import ExpertProfile

            notify(db, db.get(ExpertProfile, m.expert_id).user_id, "project_announcement", f"{project.name}: {r.title}",
                   r.body[:200], f"/expert/projects/{project.id}")
    return r


def attach_file(db: Session, r: ProjectResource, filename: str, data: bytes, actor: User) -> ProjectResource:
    if r.kind != "document":
        raise DomainError("not_a_document", "Files can only be attached to document resources", 422)
    content_type, _digest = check_upload(filename, data, list(DOC_TYPES))
    r.filename, r.content_type, r.size_bytes = safe_filename(filename), content_type, len(data)
    # A new key per upload: the previous object stays intact until this metadata commits, and concurrent
    # replacements can't leave one upload's metadata pointing at another's bytes.
    r.storage_key = f"projects/{r.project_id}/hub/{r.id}/{uuid.uuid4()}"
    get_storage().put(r.storage_key, data, content_type)
    audit.record(db, actor_id=actor.id, entity_type="project_resource", entity_id=r.id, action="hub_file_attached")
    return r


def out(r: ProjectResource, ops: bool = False) -> dict:
    d = {"id": str(r.id), "kind": r.kind, "title": r.title, "body": r.body, "url": r.url, "pinned": r.pinned,
         "file": {"filename": r.filename, "size_bytes": r.size_bytes} if r.storage_key else None,
         "updated_at": r.updated_at.isoformat() if r.updated_at else None}
    if ops:
        d |= {"audience": r.audience, "position": r.position, "published": r.published}
    return d


def get_resource(db: Session, resource_id: uuid.UUID) -> ProjectResource:
    r = db.get(ProjectResource, resource_id)
    if r is None:
        raise not_found("Resource")
    return r
