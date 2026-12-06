import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import not_found
from app.core.security import current_user, require_expert, require_ops
from app.integrations.storage import get_storage
from app.modules.assessments.router import _send
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile
from app.modules.interviews import service
from app.modules.interviews.models import InterviewAudio, InterviewSession, InterviewTemplate

router = APIRouter(prefix="/api/v1", tags=["interviews"])


class QuestionIn(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    prompt: str = Field(min_length=5, max_length=1000)
    guidance: str = Field("", max_length=1000)  # for reviewers; not shown to the expert
    max_minutes: int = Field(3, ge=1, le=15)


class TemplateIn(BaseModel):
    name: str = Field(min_length=3, max_length=160)
    description: str = Field("", max_length=2000)
    questions: list[QuestionIn] = Field(min_length=1, max_length=8)


class InviteIn(BaseModel):
    template_id: uuid.UUID
    expert_id: uuid.UUID
    application_id: uuid.UUID | None = None
    due_days: int = Field(7, ge=1, le=30)


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=6000)


class DecideIn(BaseModel):
    outcome: Literal["passed", "failed", "follow_up"]
    reason: str = Field(min_length=5, max_length=4000)
    scores: dict[str, Annotated[int, Field(ge=1, le=5)]] | None = None  # human scores, 1 to 5 per dimension


def _tpl(t: InterviewTemplate) -> dict:
    return {"id": str(t.id), "name": t.name, "description": t.description, "questions": t.questions}


@router.get("/ops/interview-templates")
def templates(_: User = Depends(require_ops), db: Session = Depends(get_db)):
    return [_tpl(t) for t in db.scalars(select(InterviewTemplate).order_by(InterviewTemplate.created_at.desc())).all()]


@router.post("/ops/interview-templates", status_code=201)
def create_template(body: TemplateIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    t = service.create_template(db, body.name, body.description, [q.model_dump() for q in body.questions], user)
    db.commit()
    return _tpl(t)


@router.post("/ops/interviews", status_code=201)
def invite(body: InviteIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    s = service.invite(db, body.template_id, body.expert_id, body.application_id, body.due_days, user)
    db.commit()
    return service.ops_view(db, s)


@router.get("/ops/interviews")
def list_interviews(status: str | None = None, _: User = Depends(require_ops), db: Session = Depends(get_db)):
    stmt = select(InterviewSession).order_by(InterviewSession.created_at.desc()).limit(200)
    if status:
        stmt = stmt.where(InterviewSession.status == status)
    return [{"id": str(s.id), "expert_name": db.get(ExpertProfile, s.expert_id).full_name, "template": db.get(InterviewTemplate, s.template_id).name,
             "status": s.status, "outcome": s.outcome, "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None}
            for s in db.scalars(stmt).all()]


@router.get("/ops/interviews/{session_id}")
def ops_detail(session_id: uuid.UUID, _: User = Depends(require_ops), db: Session = Depends(get_db)):
    s = db.get(InterviewSession, session_id)
    if s is None:
        raise not_found("Interview")
    return service.ops_view(db, s)


@router.post("/ops/interviews/{session_id}/evaluate")
def evaluate(session_id: uuid.UUID, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    s = service.evaluate(db, session_id, user)
    db.commit()
    return service.ops_view(db, s)


@router.post("/ops/interviews/{session_id}/decide")
def decide(session_id: uuid.UUID, body: DecideIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    s = service.decide(db, session_id, body.outcome, body.reason, body.scores, user)
    db.commit()
    return service.ops_view(db, s)


@router.get("/interview-audio/{audio_id}/download")
def audio(audio_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The expert who recorded it, or ops. Never a model."""
    a = db.get(InterviewAudio, audio_id)
    if a is None:
        raise not_found("Recording")
    if not user.has_role("ops", "admin"):
        s = db.get(InterviewSession, a.session_id)
        e = db.scalar(select(ExpertProfile).where(ExpertProfile.user_id == user.id))
        if e is None or s.expert_id != e.id:
            raise not_found("Recording")
    return _send(get_storage().get(a.storage_key), a.content_type, a.filename)


@router.get("/me/interviews")
def my_interviews(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = experts.profile_for_user(db, user)
    rows = db.scalars(select(InterviewSession).where(InterviewSession.expert_id == e.id).order_by(InterviewSession.created_at.desc())).all()
    return [service.expert_view(db, s) for s in rows]


@router.get("/me/interviews/{session_id}")
def my_interview(session_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return service.expert_view(db, service._mine(db, experts.profile_for_user(db, user), session_id))


@router.post("/me/interviews/{session_id}/start")
def start(session_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    s = service.start(db, experts.profile_for_user(db, user), session_id)
    db.commit()
    return service.expert_view(db, s)


@router.put("/me/interviews/{session_id}/answers/{question_id}")
def save_text(session_id: uuid.UUID, question_id: str, body: TextIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    s = service.save_text(db, experts.profile_for_user(db, user), session_id, question_id, body.text)
    db.commit()
    return service.expert_view(db, s)


@router.post("/me/interviews/{session_id}/answers/{question_id}/audio")
def save_audio(session_id: uuid.UUID, question_id: str, file: UploadFile = File(...), user: User = Depends(require_expert),
               db: Session = Depends(get_db)):
    # Synchronous handler (runs in the threadpool): the DB transaction and storage upload never block the event loop.
    data = file.file.read(service.MAX_AUDIO + 1)
    s = service.save_audio(db, experts.profile_for_user(db, user), session_id, question_id, file.filename or "recording.webm", data)
    db.commit()
    return service.expert_view(db, s)


@router.post("/me/interviews/{session_id}/submit")
def submit(session_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    s = service.submit(db, experts.profile_for_user(db, user), session_id)
    db.commit()
    return service.expert_view(db, s)
