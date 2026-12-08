import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Response, UploadFile
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import get_db
from app.core.errors import DomainError, not_found
from app.core.security import current_user, require_expert
from app.modules.access import queues, resolve
from app.modules.access.resolve import projects_of_session, session_in_view
from app.modules.access.scope import Scope, load_scope, ops_scope, require_permission
from app.integrations.storage import get_storage
from app.modules.assessments.router import _send
from app.modules.auth.models import User
from app.modules.compliance import policy as cp
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile
from app.modules.interviews import library, live, service
from app.modules.interviews.models import InterviewAudio, InterviewSession, InterviewTemplate

router = APIRouter(prefix="/api/v1", tags=["interviews"])
_LIB = require_permission("library.manage")  # changing the shared interview library is a delegated platform task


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
    template_id: uuid.UUID | None = None  # legacy: a template's version 1
    version_id: uuid.UUID | None = None  # a published library version
    expert_id: uuid.UUID
    application_id: uuid.UUID | None = None
    due_days: int | None = Field(None, ge=1, le=60)  # default: the version's invitation expiry


class AdjustIn(BaseModel):
    extra_minutes: int = Field(0, ge=0, le=240)
    extend_days: int = Field(0, ge=0, le=30)
    reason: str = Field(min_length=10, max_length=2000)


class VoidIn(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)


class PublishIn(BaseModel):
    change_note: str | None = Field(None, max_length=1000)


class WithdrawIn(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)


class TransitionIn(BaseModel):
    job_ids: list[uuid.UUID] = Field(default_factory=list, max_length=cp.MAX_INTERVIEW_DECLARATIONS)
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=cp.MAX_INTERVIEW_DECLARATIONS)
    apply_to_open: bool = False
    reason: str = Field(min_length=10, max_length=2000)


class StartIn(BaseModel):
    """Project declarations ticked before starting (a project policy that covers interviews asks for them)."""
    declarations: list[Annotated[str, StringConstraints(max_length=200)]] = Field(default_factory=list, max_length=cp.MAX_INTERVIEW_DECLARATIONS)


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
    # Client-side save counter (increasing per question). A save older than the stored one is ignored, so a delayed
    # request can't overwrite a newer answer. Optional: clients without it keep last-write-wins.
    revision: int | None = Field(None, ge=0)


class SubmitIn(BaseModel):
    # The answers the page confirmed before submitting ({question_id: {"revision", "audio_id"}}). Optional, so older
    # clients still work; when present, submit refuses if another tab or device has changed an answer since.
    expected: dict[str, service.AnswerSnapshot] | None = None


class DecideIn(BaseModel):
    outcome: Literal["passed", "failed", "follow_up"]
    reason: str = Field(min_length=5, max_length=4000)
    scores: dict[str, Annotated[int, Field(ge=1, le=5)]] | None = None  # human scores, 1 to 5 per dimension


def _tpl(t: InterviewTemplate) -> dict:
    return {"id": str(t.id), "name": t.name, "description": t.description, "questions": t.questions}


@router.get("/ops/interview-templates")
def templates(_: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    return [_tpl(t) for t in db.scalars(select(InterviewTemplate).order_by(InterviewTemplate.created_at.desc())).all()]


@router.post("/ops/interview-templates", status_code=201)
def create_template(body: TemplateIn, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    t = service.create_template(db, body.name, body.description, [q.model_dump() for q in body.questions], scope.user)
    db.commit()
    return _tpl(t)


@router.post("/ops/interviews", status_code=201)
def invite(body: InviteIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """For an application: the application's project must be one the user manages. Without one, the interview is a
    platform qualification for the talent-pool owner."""
    if body.application_id:
        a = resolve.application(db, scope, body.application_id, lock_job=True)
        if a.expert_id != body.expert_id:
            raise DomainError("expert_mismatch", "That application belongs to another expert", 422)
    else:
        scope.require("talent.manage")
    s = service.invite(db, body.template_id, body.expert_id, body.application_id, body.due_days, scope.user,
                       version_id=body.version_id)
    db.commit()
    return service.ops_view(db, s, scope)


@router.get("/ops/interviews")
def list_interviews(status: str | None = None, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.core.db import get_locked

    expired = db.scalars(select(InterviewSession.id).where(InterviewSession.status == "in_progress",
                                                           InterviewSession.deadline_at < clock.now())).all()
    for sid in expired:
        s = get_locked(db, InterviewSession, sid)  # re-read under lock: a void or submit may have committed meanwhile
        if s is not None:
            service.finalise_if_expired(db, s)  # only acts on a session still in progress and past its deadline
    db.commit()
    # The scope predicate is part of the query, before the limit: other projects' sessions can't crowd these out.
    stmt = select(InterviewSession).where(session_in_view(scope)).order_by(InterviewSession.created_at.desc()).limit(200)
    if status:
        stmt = stmt.where(InterviewSession.status == status)
    out = []
    rows = db.scalars(stmt).all()
    for s in rows:
        meta = service._version_meta(db, s)
        out.append({"id": str(s.id), "expert_name": db.get(ExpertProfile, s.expert_id).full_name, "template": meta["name"],
                    "version": meta["version"], "source": s.source, "attempt_no": s.attempt_no, "status": s.status,
                    "outcome": s.outcome, "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None,
                    "timed": s.deadline_at is not None or bool((s.timing or {}).get("duration_minutes")),
                    "finalised_by": (s.timing or {}).get("finalised_by")})
    return out


@router.get("/ops/interviews/{session_id}")
def ops_detail(session_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.core.db import get_locked

    s = resolve.interview_session(db, scope, session_id)
    if s.status == "in_progress" and s.deadline_at is not None and s.deadline_at < clock.now():
        s = get_locked(db, InterviewSession, session_id)  # re-read under lock, as the list sweep does
        if service.finalise_if_expired(db, s):
            db.commit()
    return service.ops_view(db, s, scope)


@router.post("/ops/interviews/{session_id}/evaluate")
def evaluate(session_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.interview_session(db, scope, session_id)
    s = service.evaluate(db, session_id, scope.user)
    db.commit()
    return service.ops_view(db, s, scope)


@router.post("/ops/interviews/{session_id}/decide")
def decide(session_id: uuid.UUID, body: DecideIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    s = resolve.interview_session(db, scope, session_id)
    resolve.lock_decision_subject(db, s.expert_id)  # held to commit: no requirement can join after the check
    resolve.check_decide(scope, resolve.decision_projects_of_session(db, s), "talent.manage", "Interview")
    s = service.decide(db, session_id, body.outcome, body.reason, body.scores, scope.user)
    db.commit()
    return service.ops_view(db, s, scope)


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
    else:
        try:
            resolve.interview_session(db, load_scope(db, user), a.session_id)
        except DomainError:
            raise not_found("Recording") from None
    return _send(get_storage().get(a.storage_key), a.content_type, a.filename)


@router.get("/me/interviews")
def my_interviews(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = experts.profile_for_user(db, user)
    rows = db.scalars(select(InterviewSession).where(InterviewSession.expert_id == e.id).order_by(InterviewSession.created_at.desc())).all()
    return [service.expert_view(db, s) for s in rows]


@router.get("/me/interviews/{session_id}")
def my_interview(session_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    s = service._mine(db, experts.profile_for_user(db, user), session_id, lock=True)
    if service.finalise_if_expired(db, s):
        db.commit()
    return service.expert_view(db, s)


@router.post("/me/interviews/{session_id}/start")
def start(session_id: uuid.UUID, body: StartIn | None = None, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    s = service.start(db, experts.profile_for_user(db, user), session_id, (body or StartIn()).declarations)
    db.commit()
    return service.expert_view(db, s)


@router.put("/me/interviews/{session_id}/answers/{question_id}")
def save_text(session_id: uuid.UUID, question_id: str, body: TextIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    s = service.save_text(db, experts.profile_for_user(db, user), session_id, question_id, body.text,
                          revision=body.revision)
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
def submit(session_id: uuid.UUID, body: SubmitIn | None = None, user: User = Depends(require_expert),
           db: Session = Depends(get_db)):
    s = service.submit(db, experts.profile_for_user(db, user), session_id, expected=body.expected if body else None)
    db.commit()
    return service.expert_view(db, s)


# --- Live AI interview (experimental) ----------------------------------------------------------------------------------

class LiveJoinIn(BaseModel):
    model_config = {"extra": "forbid"}
    consent: bool = False
    declarations: list[Annotated[str, StringConstraints(max_length=200)]] = Field(default_factory=list, max_length=cp.MAX_INTERVIEW_DECLARATIONS)


@router.get("/interviews/live/availability")
def live_availability(_: User = Depends(current_user), db: Session = Depends(get_db)):
    return {**live.availability(db), "disclosure": live.disclosure()}


@router.get("/me/interviews/{session_id}/live")
def live_state(session_id: uuid.UUID, response: Response, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = experts.profile_for_user(db, user)
    s = service._mine(db, e, session_id, lock=True)
    service.finalise_if_expired(db, s)
    out = live.state(db, e, session_id, locked=s)
    db.commit()
    response.headers["Cache-Control"] = "private, no-store"  # transcript and room token: never in shared caches
    return out


@router.post("/me/interviews/{session_id}/live/join")
def live_join(session_id: uuid.UUID, body: LiveJoinIn, response: Response, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    out = live.join(db, experts.profile_for_user(db, user), user, session_id, body.consent, body.declarations)
    db.commit()
    response.headers["Cache-Control"] = "private, no-store"  # transcript and room token: never in shared caches
    return out


@router.post("/me/interviews/{session_id}/live/end")
def live_end(session_id: uuid.UUID, response: Response, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    out = live.request_end(db, experts.profile_for_user(db, user), session_id)
    db.commit()
    response.headers["Cache-Control"] = "private, no-store"  # transcript and room token: never in shared caches
    return out


@router.post("/me/interviews/{session_id}/written")
def choose_written(session_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    s = live.choose_written(db, experts.profile_for_user(db, user), session_id)
    db.commit()
    return service.expert_view(db, s)


# --- Library (ops) ----------------------------------------------------------------------------------------------------

@router.post("/ops/interview-library/draft")
def draft_interview(body: library.InterviewDraftIn, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    """AI (or template) draft for the builder; nothing is saved."""
    out = library.draft_interview(db, body, scope.user.id)
    db.commit()  # usage row only
    return out


@router.get("/ops/interview-library")
def library_list(_: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.modules.interviews.models import InterviewDefinition

    return [library.definition_out(db, d, full=False) | {"latest": library.version_out(db, d.latest_published) if d.latest_published else None}
            for d in db.scalars(select(InterviewDefinition).order_by(InterviewDefinition.name)).all()]


@router.post("/ops/interview-library", status_code=201)
def library_create(body: library.DefinitionIn, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    d = library.create_definition(db, body, scope.user)
    db.commit()
    return library.definition_out(db, d, scope=scope)


@router.get("/ops/interview-library/{definition_id}")
def library_detail(definition_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    return library.definition_out(db, library.get_definition(db, definition_id), scope=scope)


@router.put("/ops/interview-library/{definition_id}")
def library_update(definition_id: uuid.UUID, body: library.DefinitionMetaIn, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    d = library.update_definition(db, definition_id, body, scope.user)
    db.commit()
    return library.definition_out(db, d, scope=scope)


@router.post("/ops/interview-library/{definition_id}/drafts", status_code=201)
def library_new_draft(definition_id: uuid.UUID, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    v = library.new_draft(db, definition_id, scope.user)
    db.commit()
    return library.version_out(db, v)


@router.put("/ops/interview-versions/{version_id}")
def version_update(version_id: uuid.UUID, body: library.VersionIn, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    v = library.update_draft(db, version_id, body, scope.user)
    db.commit()
    return library.version_out(db, v)


@router.post("/ops/interview-versions/{version_id}/publish")
def version_publish(version_id: uuid.UUID, body: PublishIn | None = None, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    v = library.publish(db, version_id, scope.user, body.change_note if body else None)
    db.commit()
    return library.version_out(db, v, usage=True, scope=scope)


@router.get("/ops/interview-versions/{version_id}/preview")
def version_preview(version_id: uuid.UUID, _: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Exactly what a candidate would see: no rubric, reviewer guidance or example questions."""
    v = library.get_version(db, version_id)
    return {"name": v.definition.name, "description": v.definition.description, "version": v.version, "status": v.status,
            "instructions": v.instructions, "answer_formats": list(v.answer_formats), "duration_minutes": v.duration_minutes,
            "max_attempts": v.max_attempts, "invitation_expiry_days": v.invitation_expiry_days, "adaptive": v.adaptive,
            "questions": [{"id": q["id"], "prompt": q["prompt"], "type": q.get("type", "open"), "required": q.get("required", True),
                           "max_minutes": q.get("max_minutes")} for q in v.questions], "note": library.NOT_GUARANTEE}


@router.post("/ops/interview-versions/{version_id}/transition")
def version_transition(version_id: uuid.UUID, body: TransitionIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Adopt a published version on the user's own jobs and projects (the shared version itself doesn't change)."""
    for jid in body.job_ids:
        resolve.job(db, scope, jid)
    for pid in body.project_ids:
        scope.check(pid, None, "Project")
    out = library.transition(db, version_id, body.job_ids, body.project_ids, body.apply_to_open, body.reason, scope.user)
    db.commit()
    return out


@router.post("/ops/interview-requirements/{requirement_id}/withdraw")
def requirement_withdraw(requirement_id: uuid.UUID, body: WithdrawIn, scope: Scope = Depends(ops_scope),
                         db: Session = Depends(get_db)):
    from app.modules.interviews.models import InterviewRequirement

    req = db.get(InterviewRequirement, requirement_id)
    if req is None:
        raise not_found("Requirement")
    if req.application_id:
        resolve.application(db, scope, req.application_id, lock_job=True)
    else:
        resolve.membership(db, scope, req.membership_id)
    r = library.withdraw_requirement(db, requirement_id, body.reason, scope.user)
    db.commit()
    return {"requirement_id": str(r.id), "status": r.status}


@router.post("/ops/interviews/{session_id}/adjust")
def adjust(session_id: uuid.UUID, body: AdjustIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    s = resolve.interview_session(db, scope, session_id)
    resolve.lock_decision_subject(db, s.expert_id)  # held to commit: no requirement can join after the check
    resolve.check_decide(scope, resolve.decision_projects_of_session(db, s), "talent.manage", "Interview")
    s = service.adjust(db, session_id, body.extra_minutes, body.extend_days, body.reason, scope.user)
    db.commit()
    return service.ops_view(db, s, scope)


@router.post("/ops/interviews/{session_id}/void")
def void(session_id: uuid.UUID, body: VoidIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    s = resolve.interview_session(db, scope, session_id)
    resolve.lock_decision_subject(db, s.expert_id)  # held to commit: no requirement can join after the check
    resolve.check_decide(scope, resolve.decision_projects_of_session(db, s), "talent.manage", "Interview")
    s = service.void(db, session_id, body.reason, scope.user)
    db.commit()
    return service.ops_view(db, s, scope)


# --- Catalogue (expert) -----------------------------------------------------------------------------------------------

@router.get("/me/interview-catalogue")
def my_catalogue(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return library.catalogue(db, experts.profile_for_user(db, user))


@router.post("/me/interview-catalogue/{version_id}/start", status_code=201)
def catalogue_start(version_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    s = library.start_from_catalogue(db, experts.profile_for_user(db, user), version_id, user)
    db.commit()
    return service.expert_view(db, s)


@router.post("/me/interviews/{session_id}/followup")
def followup(session_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    s = library.next_followup(db, experts.profile_for_user(db, user), session_id)
    db.commit()
    return service.expert_view(db, s)
