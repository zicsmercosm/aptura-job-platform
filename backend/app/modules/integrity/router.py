import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import require_expert, require_ops
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.integrity import service

router = APIRouter(prefix="/api/v1", tags=["integrity"])
Subject = Literal["attempt", "proposal"]


class NoteIn(BaseModel):
    text: str = Field(min_length=3, max_length=2000)


class FollowupsIn(BaseModel):
    questions: list[str] = Field(min_length=1, max_length=5)
    ai_suggested: bool = False


class DecideIn(BaseModel):
    decision: Literal["dismissed", "confirmed_violation"]
    reason: str = Field(min_length=10, max_length=2000)


class RespondIn(BaseModel):
    response: str = Field(min_length=10, max_length=4000)


@router.get("/ops/integrity")
def queue(status: str | None = None, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    return {"detector": service.detector_status(), "signals": [service.signal_out(s, True) for s in service.ops_queue(db, status)]}


@router.get("/ops/integrity/{subject_type}/{subject_id}")
def subject(subject_type: Subject, subject_id: uuid.UUID, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    return {"detector": service.detector_status(),
            "signals": [service.signal_out(s, True) for s in service.for_subject(db, subject_type, subject_id)]}


@router.post("/ops/integrity/{subject_type}/{subject_id}/notes", status_code=201)
def note(subject_type: Subject, subject_id: uuid.UUID, body: NoteIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    s = service.add_note(db, subject_type, subject_id, body.text, user)
    db.commit()
    return service.signal_out(s, True)


@router.post("/ops/integrity/{subject_type}/{subject_id}/followups/suggest")
def suggest(subject_type: Subject, subject_id: uuid.UUID, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    out = service.suggest_followups(db, subject_type, subject_id)
    db.commit()  # usage only
    return out


@router.post("/ops/integrity/{subject_type}/{subject_id}/followups", status_code=201)
def send_followups(subject_type: Subject, subject_id: uuid.UUID, body: FollowupsIn, user: User = Depends(require_ops),
                   db: Session = Depends(get_db)):
    s = service.add_followups(db, subject_type, subject_id, body.questions, body.ai_suggested, user)
    db.commit()
    return service.signal_out(s, True)


@router.post("/ops/integrity/signals/{signal_id}/share")
def share(signal_id: uuid.UUID, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    s = service.share(db, signal_id, user)
    db.commit()
    return service.signal_out(s, True)


@router.post("/ops/integrity/signals/{signal_id}/decide")
def decide(signal_id: uuid.UUID, body: DecideIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    s = service.decide(db, signal_id, body.decision, body.reason, user)
    db.commit()
    return service.signal_out(s, True)


@router.get("/me/integrity")
def mine(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = experts.profile_for_user(db, user)
    return [service.signal_out(s, False) for s in service.mine(db, e)]


@router.post("/me/integrity/{signal_id}/respond")
def respond(signal_id: uuid.UUID, body: RespondIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    s = service.respond(db, experts.profile_for_user(db, user), signal_id, body.response, user)
    db.commit()
    return service.signal_out(s, False)
