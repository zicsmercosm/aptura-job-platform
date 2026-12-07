import uuid
from datetime import date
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
def queue(status: str | None = None, project_id: uuid.UUID | None = None, subject_type: Subject | None = None,
          action: Literal["review", "awaiting_expert", "decide", "none"] | None = None, since: date | None = None,
          until: date | None = None, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    """Filterable by project, submission type, review status, date and the action required. Expert identity is shown
    to ops only (as before); nothing here changes an outcome."""
    from datetime import datetime, time, timedelta, timezone

    def at(d, plus=0):
        return datetime.combine(d + timedelta(days=plus), time.min, tzinfo=timezone.utc) if d else None

    rows = service.ops_queue(db, status, project_id=project_id, subject_type=subject_type, action=action,
                             since=at(since), until=at(until, 1))
    cache: dict = {}
    from app.modules.experts.models import ExpertProfile

    out = []
    for s in rows:
        e = db.get(ExpertProfile, s.expert_id)
        out.append(service.signal_out(s, True) | {"context": service.subject_context(db, s, cache),
                                                  "action_required": service.action_required(s),
                                                  "expert_name": e.full_name if e else None})
    # Project choices come from every signal matching the other filters (not just the 200 shown), so picking a
    # project never hides the rest of the list and older projects stay selectable.
    pool = service.ops_queue(db, status, subject_type=subject_type, action=action, since=at(since), until=at(until, 1),
                             limit=None)
    projects = {p["id"]: p["name"] for r in pool for p in service.subject_context(db, r, cache)["projects"]}
    return {"detector": service.detector_status(), "signals": out,
            "facets": {"projects": [{"id": k, "name": v} for k, v in sorted(projects.items(), key=lambda x: x[1])]}}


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
    """The expert's own shared signals, with the submission and project they concern."""
    e = experts.profile_for_user(db, user)
    cache: dict = {}
    out = []
    for s in service.mine(db, e):
        ctx = service.subject_context(db, s, cache)
        # The expert sees the submission name, projects and date: no reviewer links.
        out.append(service.signal_out(s, False) | {"context": {k: ctx[k] for k in ("subject_label", "projects", "submitted_at",
                                                                                     "reusable_qualification")},
                                                   "action_required": service.action_required(s)})
    return out


@router.post("/me/integrity/{signal_id}/respond")
def respond(signal_id: uuid.UUID, body: RespondIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    s = service.respond(db, experts.profile_for_user(db, user), signal_id, body.response, user)
    db.commit()
    return service.signal_out(s, False)
