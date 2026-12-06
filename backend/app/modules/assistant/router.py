import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import require_expert, require_ops
from app.modules.assistant import service
from app.modules.auth.models import User
from app.modules.experts import service as experts

router = APIRouter(prefix="/api/v1", tags=["assistant"])


class AskIn(BaseModel):
    model_config = {"extra": "forbid"}  # in particular, no expert_id: identity comes from the session only
    message: str = Field(min_length=2, max_length=1000)
    route_key: Literal["dashboard", "applications", "assessment", "availability", "projects", "project", "profile",
                       "earnings", "support"] = "dashboard"
    project_id: uuid.UUID | None = None  # used only if the session's expert is a member of it


@router.post("/me/assistant")
def ask(body: AskIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    out = service.answer(db, experts.profile_for_user(db, user), body.message, body.route_key, body.project_id)
    db.commit()  # usage row only
    return out


class OpsAskIn(BaseModel):
    model_config = {"extra": "forbid"}
    message: str = Field(min_length=2, max_length=1000)
    subject_type: Literal["project", "assessment_version", "proposal_form", "attempt", "proposal"] | None = None
    subject_id: uuid.UUID | None = None


@router.post("/ops/assistant")
def ask_ops(body: OpsAskIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    from app.modules.assistant import ops

    out = ops.answer(db, body.message, body.subject_type, body.subject_id, user.id)
    db.commit()  # usage row only
    return out
