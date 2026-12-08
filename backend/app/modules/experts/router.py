import uuid

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import DomainError, forbidden, not_found
from app.core.security import current_user, require_expert
from app.modules.access.scope import Scope, ops_scope, require_permission
from app.integrations.storage import get_storage
from app.modules.auth.models import User
from app.modules.experts import service
from app.modules.experts.models import ExpertNote, ExpertProfile, IntegritySignal
from app.modules.experts.record import expert_record
from app.modules.experts.schemas import DocumentOut, NoteIn, ProfileIn, ProfileOut
from app.modules.audit import service as audit

router = APIRouter(prefix="/api/v1", tags=["experts"])


@router.get("/me/profile", response_model=ProfileOut)
def my_profile(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return service.to_profile_out(db, service.profile_for_user(db, user))


@router.put("/me/profile", response_model=ProfileOut)
def save_my_profile(body: ProfileIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    p = service.save_profile(db, service.profile_for_user(db, user), body, user)
    db.commit()
    return service.to_profile_out(db, p)


@router.post("/me/documents/cv", response_model=DocumentOut, status_code=202)
async def upload_cv(file: UploadFile = File(...), user: User = Depends(require_expert), db: Session = Depends(get_db)):
    data = await file.read()
    doc = service.upload_cv(db, service.profile_for_user(db, user), user, file.filename or "cv", data)
    db.commit()
    return service.to_document_out(doc)


@router.post("/me/documents/{doc_id}/retry", response_model=DocumentOut, status_code=202)
def retry_my_cv(doc_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    doc = service.get_document(db, doc_id)
    if doc.expert_id != service.profile_for_user(db, user).id:
        raise not_found("Document")
    service.retry_cv(db, doc, user)
    db.commit()
    return service.to_document_out(doc)


@router.get("/documents/{doc_id}/download")
def download(doc_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The owner can download their CV. Ops: a CV when the expert works with (or applied to) a project they manage;
    identity documents only for the talent-pool owner (admin or talent.manage)."""
    doc = service.get_document(db, doc_id)
    owner = db.scalar(select(ExpertProfile.user_id).where(ExpertProfile.id == doc.expert_id)) == user.id
    allowed = owner and doc.kind == "cv"
    if not allowed and user.has_role("ops", "admin"):
        from app.modules.access.resolve import expert_access
        from app.modules.access.scope import load_scope

        level = expert_access(db, load_scope(db, user), doc.expert_id)
        allowed = level == "full" or (level == "project" and doc.kind == "cv")
    if not allowed:
        raise forbidden()
    data = get_storage().get(doc.storage_key)
    return Response(data, media_type=doc.content_type, headers={
        "Content-Disposition": f'inline; filename="{doc.filename}"', "Cache-Control": "private, no-store"})


# --- Ops ------------------------------------------------------------------------------------------

@router.get("/ops/experts/{expert_id}")
def get_expert_record(expert_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    return expert_record(db, expert_id, scope)


@router.post("/ops/experts/{expert_id}/notes", status_code=201)
def add_note(expert_id: uuid.UUID, body: NoteIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """A note belongs to a project the expert is linked to (the one given, else the selected project); only the
    talent-pool owner can leave a general note with no project."""
    from app.modules.access.resolve import expert_access, expert_projects

    if db.get(ExpertProfile, expert_id) is None:
        raise not_found("Expert")
    level = expert_access(db, scope, expert_id)
    project_id = body.project_id or scope.selected
    if project_id is not None:
        scope.check(project_id, None, "Project")
        if project_id not in expert_projects(db, expert_id):
            raise DomainError("not_linked", "This expert isn't linked to that project", 422)
    elif level != "full":
        raise not_found("Expert") if level == "summary" else DomainError(
            "project_required", "Choose which of your projects this note is for", 422)
    note = ExpertNote(expert_id=expert_id, author_id=scope.user.id, body=body.body, project_id=project_id)
    db.add(note)
    db.flush()
    audit.record(db, actor_id=scope.user.id, entity_type="note", entity_id=note.id, expert_id=expert_id,
                 action="note_added", project_id=project_id)
    db.commit()
    return {"id": str(note.id)}


@router.post("/ops/documents/{doc_id}/retry", response_model=DocumentOut, status_code=202)
def ops_retry_cv(doc_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.modules.access.resolve import expert_access

    doc = service.get_document(db, doc_id)
    if expert_access(db, scope, doc.expert_id) == "summary":
        raise not_found("Document")
    service.retry_cv(db, doc, scope.user)
    db.commit()
    return service.to_document_out(doc)


@router.post("/ops/integrity/{signal_id}")
def resolve_signal(signal_id: uuid.UUID, status: str, scope: Scope = Depends(require_permission("talent.manage")),
                   db: Session = Depends(get_db)):
    """Duplicate-account signals are platform reviews for the talent-pool owner."""
    user = scope.user
    sig = db.get(IntegritySignal, signal_id)
    if sig is None or status not in ("dismissed", "confirmed", "open"):
        raise not_found("Signal")
    sig.status = status
    audit.record(db, actor_id=user.id, entity_type="integrity_signal", entity_id=sig.id, expert_id=sig.expert_id, action=f"signal_{status}")
    db.commit()
    return {"status": status}
