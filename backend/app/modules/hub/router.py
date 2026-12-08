import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import not_found
from app.core.security import current_user, require_expert
from app.modules.access import resolve
from app.modules.access.scope import Scope, load_scope, ops_scope
from app.integrations.storage import get_storage
from app.modules.assessments.router import _send
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile
from app.modules.hub import service
from app.modules.hub.models import ProjectResource

router = APIRouter(prefix="/api/v1", tags=["hub"])


class ResourceIn(BaseModel):
    kind: Literal["introduction", "instructions", "document", "video", "faq", "announcement", "external_workspace",
                  "working_policy", "payment_policy", "example", "training"]
    title: str = Field(min_length=2, max_length=200)
    body: str = Field("", max_length=20000)
    url: str | None = Field(None, max_length=500)
    audience: Literal["team", "invitees"] = "team"
    position: int = Field(0, ge=0, le=1000)
    published: bool = True
    pinned: bool = False


@router.get("/ops/projects/{project_id}/hub")
def ops_hub(project_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.project(db, scope, project_id)
    rows = db.scalars(select(ProjectResource).where(ProjectResource.project_id == project_id)
                      .order_by(ProjectResource.pinned.desc(), ProjectResource.position, ProjectResource.created_at)).all()
    return [service.out(r, ops=True) for r in rows]


@router.post("/ops/projects/{project_id}/hub", status_code=201)
def add_resource(project_id: uuid.UUID, body: ResourceIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    r = service.upsert(db, resolve.project(db, scope, project_id), body.model_dump(), scope.user)
    db.commit()
    return service.out(r, ops=True)


@router.put("/ops/hub-resources/{resource_id}")
def edit_resource(resource_id: uuid.UUID, body: ResourceIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    r = resolve.by_project_column(db, scope, ProjectResource, resource_id, "Resource")
    service.upsert(db, resolve.project(db, scope, r.project_id), body.model_dump(), scope.user, r)
    db.commit()
    return service.out(r, ops=True)


@router.post("/ops/hub-resources/{resource_id}/file")
async def upload(resource_id: uuid.UUID, file: UploadFile = File(...), scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    r = resolve.by_project_column(db, scope, ProjectResource, resource_id, "Resource")
    service.attach_file(db, r, file.filename or "document", await file.read(), scope.user)
    db.commit()
    return service.out(r, ops=True)


@router.get("/me/projects/{project_id}/hub")
def my_hub(project_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = experts.profile_for_user(db, user)
    m = service.membership(db, project_id, e.id)
    items = service.visible_resources(db, project_id, e.id)
    return {"project_id": str(project_id), "project_name": m.project.name, "membership_status": m.status,
            "resources": [service.out(r) for r in items]}


@router.get("/hub-resources/{resource_id}/download")
def download(resource_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = db.get(ProjectResource, resource_id)
    if r is None or not r.storage_key:
        raise not_found("File")
    # Ops managing the project may download any of its files; otherwise (an expert, or an ops account that is also a
    # member of a project it doesn't manage) the expert membership and audience rules apply.
    if not (user.has_role("ops", "admin") and load_scope(db, user).can_access(r.project_id)):
        e = db.scalar(select(ExpertProfile).where(ExpertProfile.user_id == user.id))
        if e is None or not r.published or r.audience not in service.audiences_for(service.membership(db, r.project_id, e.id)):
            raise not_found("File")
    return _send(get_storage().get(r.storage_key), r.content_type, r.filename)
