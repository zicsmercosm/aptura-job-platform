import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import require_expert
from app.modules.access import resolve
from app.modules.access.queues import in_view_any
from app.modules.access.scope import Scope, ops_scope
from app.core.errors import not_found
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


def _scoped_context(ctx: dict, scope: Scope) -> dict:
    """A shared qualification can count for several projects: name only the ones in the user's view, and say how many
    others there are without naming them."""
    mine = [p for p in ctx["projects"] if scope.in_view(uuid.UUID(p["id"]))]
    return ctx | {"projects": mine, "other_projects": len(ctx["projects"]) - len(mine)}


def _check_subject(db: Session, scope: Scope, subject_type: str, subject_id: uuid.UUID) -> None:
    resolve.check_any(scope, resolve.subject_projects(db, subject_type, subject_id), "talent.manage", "Submission")


def _check_signal(db: Session, scope: Scope, signal_id: uuid.UUID) -> None:
    from app.modules.integrity.models import SubmissionSignal

    sig = db.get(SubmissionSignal, signal_id)
    if sig is None:
        raise not_found("Signal")
    _check_subject(db, scope, sig.subject_type, sig.subject_id)


@router.get("/ops/integrity")
def queue(status: str | None = None, project_id: uuid.UUID | None = None, subject_type: Subject | None = None,
          action: Literal["review", "awaiting_expert", "decide", "none"] | None = None, since: date | None = None,
          until: date | None = None, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Filterable by project, submission type, review status, date and the action required. Expert identity is shown
    to ops only (as before); nothing here changes an outcome."""
    from datetime import datetime, time, timedelta, timezone

    def at(d, plus=0):
        return datetime.combine(d + timedelta(days=plus), time.min, tzinfo=timezone.utc) if d else None

    if project_id is not None and not scope.in_view(project_id):
        raise not_found("Project")
    projects_cache: dict = {}

    def keep(sig):
        key = (sig.subject_type, sig.subject_id)
        if key not in projects_cache:
            projects_cache[key] = resolve.subject_projects(db, sig.subject_type, sig.subject_id)
        return in_view_any(scope, projects_cache[key])

    rows = service.ops_queue(db, status, project_id=project_id, subject_type=subject_type, action=action,
                             since=at(since), until=at(until, 1), keep=keep)
    cache: dict = {}
    from app.modules.experts.models import ExpertProfile

    out = []
    for s in rows:
        e = db.get(ExpertProfile, s.expert_id)
        out.append(service.signal_out(s, True) | {"context": _scoped_context(service.subject_context(db, s, cache), scope),
                                                  "action_required": service.action_required(s),
                                                  "expert_name": e.full_name if e else None})
    # Project choices come from every signal matching the other filters (not just the 200 shown), so picking a
    # project never hides the rest of the list and older projects stay selectable.
    pool = service.ops_queue(db, status, subject_type=subject_type, action=action, since=at(since), until=at(until, 1),
                             limit=None, keep=keep)
    projects = {p["id"]: p["name"] for r in pool for p in _scoped_context(service.subject_context(db, r, cache), scope)["projects"]}
    return {"detector": service.detector_status(), "signals": out,
            "facets": {"projects": [{"id": k, "name": v} for k, v in sorted(projects.items(), key=lambda x: x[1])]}}


@router.get("/ops/integrity/{subject_type}/{subject_id}")
def subject(subject_type: Subject, subject_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    _check_subject(db, scope, subject_type, subject_id)
    return {"detector": service.detector_status(),
            "signals": [service.signal_out(s, True) for s in service.for_subject(db, subject_type, subject_id)]}


@router.post("/ops/integrity/{subject_type}/{subject_id}/notes", status_code=201)
def note(subject_type: Subject, subject_id: uuid.UUID, body: NoteIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    _check_subject(db, scope, subject_type, subject_id)
    s = service.add_note(db, subject_type, subject_id, body.text, scope.user)
    db.commit()
    return service.signal_out(s, True)


@router.post("/ops/integrity/{subject_type}/{subject_id}/followups/suggest")
def suggest(subject_type: Subject, subject_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    _check_subject(db, scope, subject_type, subject_id)
    out = service.suggest_followups(db, subject_type, subject_id)
    db.commit()  # usage only
    return out


@router.post("/ops/integrity/{subject_type}/{subject_id}/followups", status_code=201)
def send_followups(subject_type: Subject, subject_id: uuid.UUID, body: FollowupsIn, scope: Scope = Depends(ops_scope),
                   db: Session = Depends(get_db)):
    _check_subject(db, scope, subject_type, subject_id)
    s = service.add_followups(db, subject_type, subject_id, body.questions, body.ai_suggested, scope.user)
    db.commit()
    return service.signal_out(s, True)


@router.post("/ops/integrity/signals/{signal_id}/share")
def share(signal_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    _check_signal(db, scope, signal_id)
    s = service.share(db, signal_id, scope.user)
    db.commit()
    return service.signal_out(s, True)


@router.post("/ops/integrity/signals/{signal_id}/decide")
def decide(signal_id: uuid.UUID, body: DecideIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    _check_signal(db, scope, signal_id)
    s = service.decide(db, signal_id, body.decision, body.reason, scope.user)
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
