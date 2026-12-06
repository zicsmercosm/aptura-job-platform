import uuid

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import forbidden, not_found
from app.core.security import current_user, require_expert, require_ops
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
    """Owner or ops can download a CV; identity documents are ops-only."""
    doc = service.get_document(db, doc_id)
    is_ops = user.has_role("ops", "admin")
    owner = db.scalar(select(ExpertProfile.user_id).where(ExpertProfile.id == doc.expert_id)) == user.id
    if not (is_ops or (owner and doc.kind == "cv")):
        raise forbidden()
    data = get_storage().get(doc.storage_key)
    return Response(data, media_type=doc.content_type, headers={
        "Content-Disposition": f'inline; filename="{doc.filename}"', "Cache-Control": "private, no-store"})


# --- Ops ------------------------------------------------------------------------------------------

@router.get("/ops/experts/{expert_id}")
def get_expert_record(expert_id: uuid.UUID, _: User = Depends(require_ops), db: Session = Depends(get_db)):
    return expert_record(db, expert_id)


@router.post("/ops/experts/{expert_id}/notes", status_code=201)
def add_note(expert_id: uuid.UUID, body: NoteIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    if db.get(ExpertProfile, expert_id) is None:
        raise not_found("Expert")
    note = ExpertNote(expert_id=expert_id, author_id=user.id, body=body.body)
    db.add(note)
    db.flush()
    audit.record(db, actor_id=user.id, entity_type="note", entity_id=note.id, expert_id=expert_id, action="note_added")
    db.commit()
    return {"id": str(note.id)}


@router.post("/ops/documents/{doc_id}/retry", response_model=DocumentOut, status_code=202)
def ops_retry_cv(doc_id: uuid.UUID, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    doc = service.get_document(db, doc_id)
    service.retry_cv(db, doc, user)
    db.commit()
    return service.to_document_out(doc)


@router.post("/ops/integrity/{signal_id}")
def resolve_signal(signal_id: uuid.UUID, status: str, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    sig = db.get(IntegritySignal, signal_id)
    if sig is None or status not in ("dismissed", "confirmed", "open"):
        raise not_found("Signal")
    sig.status = status
    audit.record(db, actor_id=user.id, entity_type="integrity_signal", entity_id=sig.id, expert_id=sig.expert_id, action=f"signal_{status}")
    db.commit()
    return {"status": status}
