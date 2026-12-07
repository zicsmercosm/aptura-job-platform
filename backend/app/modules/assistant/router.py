import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import require_expert
from app.modules.access.scope import Scope, ops_scope
from app.modules.assistant import service
from app.modules.auth.models import User
from app.modules.experts import service as experts

router = APIRouter(prefix="/api/v1", tags=["assistant"])


class TurnIn(BaseModel):
    model_config = {"extra": "forbid"}
    role: Literal["user", "assistant"]
    text: str = Field(max_length=2000)


class AskIn(BaseModel):
    model_config = {"extra": "forbid"}  # in particular, no expert_id or mode: both come from the session and database
    message: str = Field(min_length=2, max_length=1000)
    route_key: Literal["dashboard", "applications", "application", "assessment", "availability", "projects", "project",
                       "profile", "earnings", "support", "jobs", "job", "proposals", "proposal", "interviews", "interview",
                       "onboarding", "integrity"] = "dashboard"
    project_id: uuid.UUID | None = None  # used only if the session's expert is a member of it
    history: list[TurnIn] = Field(default_factory=list, max_length=8)  # untrusted; never changes the mode


@router.get("/me/assistant/mode")
def my_mode(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    """Independent-work mode, decided by the server; the panel shows its notice before the first question."""
    return service.mode(db, experts.profile_for_user(db, user))


@router.post("/me/assistant")
def ask(body: AskIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    out = service.answer(db, experts.profile_for_user(db, user), body.message, body.route_key, body.project_id,
                         [t.model_dump() for t in body.history])
    db.commit()  # usage and outcome metadata only; no question or answer text
    return out


class OpsAskIn(BaseModel):
    model_config = {"extra": "forbid"}
    message: str = Field(min_length=2, max_length=1000)
    subject_type: Literal["project", "assessment_version", "proposal_form", "attempt", "proposal"] | None = None
    subject_id: uuid.UUID | None = None
    page: Literal["compliance", "integrity", "assessments", "proposals", "projects", "jobs", "interviews", "dashboard",
                  "capacity", "talent", "earnings", "hub"] | None = None


@router.get("/ops/assistant/subjects")
def ops_subjects(type: Literal["project", "assessment_version", "proposal_form", "attempt", "proposal"], q: str = "",
                 scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.modules.assistant import ops

    return ops.subjects(db, scope, type, q)


@router.post("/ops/assistant")
def ask_ops(body: OpsAskIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """The project comes from the validated X-Project-Scope selection; the body can't name one."""
    from app.modules.assistant import ops

    out = ops.answer(db, scope, body.message, body.subject_type, body.subject_id, body.page)
    db.commit()  # usage row only
    return out
