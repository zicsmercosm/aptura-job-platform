import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import get_db
from app.core.errors import not_found
from app.core.security import current_user, require_expert
from app.modules.access import queues, resolve
from app.modules.access.resolve import expert_access
from app.modules.access.scope import Scope, load_scope, ops_scope, require_permission
from app.integrations.storage import get_storage
from app.modules.assessments import authoring, service
from app.modules.assessments.grading import candidate_questions
from app.modules.assessments.models import (AssessmentAttempt, AssessmentDefinition, AssessmentFile, AssessmentVersion,
                                            AttemptFile, AttemptGrant, PilotReview)
from app.modules.assessments.schemas import (AssessmentIn, AssessmentOut, GenerateIn, GrantIn, PilotFeedbackIn, PilotInviteIn,
                                             DraftIn, ReviewIn, StartIn, SubmitIn, VersionIn, VersionSummary)
from app.modules.compliance.notices import policy_text
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile

router = APIRouter(prefix="/api/v1", tags=["assessments"])
_LIB = require_permission("library.manage")  # changing the shared library is a delegated platform task


def _summary(v: AssessmentVersion) -> VersionSummary:
    return VersionSummary(id=v.id, version=v.version, question_count=len(v.questions), passing_score=v.passing_score,
                          max_attempts=v.max_attempts, validity_days=v.validity_days, time_limit_minutes=v.time_limit_minutes,
                          auto_decide=v.auto_decide, created_at=v.created_at, status=v.status, published_at=v.published_at,
                          generation={k: (v.generation or {}).get(k) for k in ("source", "model", "prompt_version", "dropped_questions", "dropped_reasons")} if v.generation else None)


def _out(d: AssessmentDefinition) -> AssessmentOut:
    published = [v for v in d.versions if v.status == "published"]
    # `latest` is the newest published version (what jobs and projects can attach); drafts are listed in `versions`.
    return AssessmentOut(id=d.id, name=d.name, description=d.description, kind=d.kind, skill_tags=d.skill_tags,
                         latest=_summary(published[-1]) if published else None, versions=[_summary(v) for v in d.versions])


def _file_out(f) -> dict:
    return {"id": str(f.id), "filename": f.filename, "content_type": f.content_type, "size_bytes": f.size_bytes}


# --- Library (ops) --------------------------------------------------------------------------------

@router.get("/ops/assessments", response_model=list[AssessmentOut])
def library(_: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """The shared assessment library: every ops user may browse and reference it; changing it needs library.manage."""
    return [_out(d) for d in db.scalars(select(AssessmentDefinition).order_by(AssessmentDefinition.name)).unique()]


@router.post("/ops/assessments", response_model=AssessmentOut, status_code=201)
def create(body: AssessmentIn, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    d = authoring.create(db, body, scope.user)
    db.commit()
    db.refresh(d)
    return _out(d)


@router.post("/ops/assessments/generate", status_code=201)
def generate(body: GenerateIn, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    """Draft an assessment from a brief with the configured LLM (or a labelled template in fixture mode). A project or
    job named as the source must be one the user can see: library.manage doesn't open every project's brief."""
    if body.project_id is not None:
        resolve.project(db, scope, body.project_id)
    if body.job_id is not None:
        resolve.job(db, scope, body.job_id)
    d = authoring.generate(db, body, scope.user)
    db.commit()
    db.refresh(d)
    return detail(d.id, scope, db)


@router.get("/ops/assessments/{definition_id}")
def detail(definition_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    d = db.get(AssessmentDefinition, definition_id)
    # Pilot reviewers are a library matter: their names and feedback are for library managers only.
    show_pilots = scope.has("library.manage")
    if d is None:
        raise not_found("Assessment")
    full = []
    for v in d.versions:
        pilots = []
        for r in (authoring.pilot_reviews(db, v.id) if show_pilots else []):
            e = db.get(ExpertProfile, r.expert_id)
            pilots.append({"id": str(r.id), "expert_id": str(e.id), "expert_name": e.full_name, "status": r.status,
                           "clarity_rating": r.clarity_rating, "difficulty_rating": r.difficulty_rating, "feedback": r.feedback,
                           "submitted_at": r.submitted_at.isoformat() if r.submitted_at else None})
        full.append({**_summary(v).model_dump(mode="json"), "instructions": v.instructions, "questions": v.questions,
                     "deliverables": v.deliverables, "policy": v.policy, "generation_full": v.generation,
                     "reference_files": [_file_out(f) for f in authoring.reference_files(db, v.id)], "pilot_reviews": pilots})
    return {**_out(d).model_dump(mode="json"), "versions_full": full}


@router.post("/ops/assessments/{definition_id}/versions", response_model=AssessmentOut, status_code=201)
def new_version(definition_id: uuid.UUID, body: VersionIn, draft: bool = False, scope: Scope = Depends(_LIB),
                db: Session = Depends(get_db)):
    user = scope.user
    """Published versions are immutable: a change is a new version (a draft with ?draft=true). Existing jobs keep the
    version they reference."""
    d = db.get(AssessmentDefinition, definition_id)
    if d is None:
        raise not_found("Assessment")
    authoring.new_version(db, d, body, user, draft)
    db.commit()
    db.refresh(d)
    return _out(d)


@router.put("/ops/assessment-versions/{version_id}")
def edit_draft(version_id: uuid.UUID, body: VersionIn, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    v = authoring.update_draft(db, version_id, body, scope.user)
    db.commit()
    return detail(v.definition_id, scope, db)


@router.post("/ops/assessment-versions/{version_id}/publish")
def publish(version_id: uuid.UUID, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    v = authoring.publish(db, version_id, scope.user)
    db.commit()
    return detail(v.definition_id, scope, db)


@router.post("/ops/assessment-versions/{version_id}/files", status_code=201)
async def add_reference_file(version_id: uuid.UUID, file: UploadFile = File(...), scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    f = authoring.add_reference_file(db, version_id, file.filename or "file", await file.read(), scope.user)
    db.commit()
    return _file_out(f)


@router.post("/ops/assessment-versions/{version_id}/pilots", status_code=201)
def invite_pilot(version_id: uuid.UUID, body: PilotInviteIn, scope: Scope = Depends(_LIB), db: Session = Depends(get_db)):
    r = authoring.invite_pilot(db, version_id, body.expert_id, scope.user)
    db.commit()
    return {"id": str(r.id), "status": r.status}


@router.post("/ops/experts/{expert_id}/assessment-versions/{version_id}/grant-attempt", status_code=201)
def grant_attempt(expert_id: uuid.UUID, version_id: uuid.UUID, body: GrantIn, scope: Scope = Depends(ops_scope),
                  db: Session = Depends(get_db)):
    """An extra attempt for an expert linked to one of the user's projects (the talent-pool owner: anyone)."""
    if expert_access(db, scope, expert_id) == "summary":
        raise not_found("Expert")
    # The extra attempt belongs to the expert; only requirements in projects this user manages are reopened.
    g = authoring.grant_attempt(db, expert_id, version_id, body.reason, scope.user,
                                in_scope=lambda pid: scope.can_access(pid) if pid else scope.has("talent.manage"))
    db.commit()
    return {"id": str(g.id), "extra": g.extra, "allowed": service.attempts_allowed(db, expert_id, db.get(AssessmentVersion, version_id))}


# --- Files (reference documents and deliverables) ----------------------------------------------------

def content_disposition(filename: str) -> str:
    """ASCII fallback plus RFC 5987 filename* so non-Latin-1 names don't break the header."""
    ascii_name = filename.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_").replace("\\", "_") or "download"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


def _send(data: bytes, content_type: str, filename: str) -> Response:
    return Response(data, media_type=content_type, headers={
        "Content-Disposition": content_disposition(filename), "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff"})


@router.get("/assessment-files/{file_id}/download")
def download_reference(file_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = db.get(AssessmentFile, file_id)
    if f is None:
        raise not_found("File")
    if not user.has_role("ops", "admin"):
        e = db.scalar(select(ExpertProfile).where(ExpertProfile.user_id == user.id))
        if e is None or not authoring.can_read_reference(db, f.version_id, e.id):
            raise not_found("File")
    return _send(get_storage().get(f.storage_key), f.content_type, f.filename)


@router.get("/attempt-files/{file_id}/download")
def download_deliverable(file_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The candidate who uploaded it, or ops. Nobody else, and never a model."""
    f = db.get(AttemptFile, file_id)
    if f is None:
        raise not_found("File")
    a = db.get(AssessmentAttempt, f.attempt_id)
    owner = db.scalar(select(ExpertProfile.user_id).where(ExpertProfile.id == a.expert_id))
    # Ops see an upload only once the attempt is submitted, and only if an answer selected it; drafts and replaced
    # uploads stay the expert's own.
    selected = str((a.answers or {}).get(f.question_id) or "") == str(f.id)
    if owner != user.id:
        if not (user.has_role("ops", "admin") and a.submitted_at is not None and selected):
            raise not_found("File")
        resolve.attempt(db, load_scope(db, user), a.id)  # the attempt must count for a project they manage
    return _send(get_storage().get(f.storage_key), f.content_type, f.filename)


# --- Review queue (ops) ---------------------------------------------------------------------------

def _attempt_full(db: Session, a: AssessmentAttempt) -> dict:
    e = db.get(ExpertProfile, a.expert_id)
    # An unsubmitted attempt is the expert's private draft (it can hold input a policy check refused, such as banking
    # details): ops see its status, not its answers or uploads.
    submitted = a.submitted_at is not None
    return {
        "id": str(a.id), "expert_id": str(e.id), "expert_name": e.full_name, "assessment": a.version.definition.name,
        "definition_id": str(a.version.definition_id), "version_id": str(a.version_id), "version": a.version.version, "attempt_no": a.attempt_no,
        "max_attempts": service.attempts_allowed(db, a.expert_id, a.version), "status": a.status, "auto_score": a.auto_score, "final_score": a.final_score,
        "passing_score": a.version.passing_score, "grading_source": a.grading_source, "grading_model": a.grading_model,
        "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None, "decision_reason": a.decision_reason,
        # Who recorded the decision; None when the result was automatic (for example an auto-marked quiz).
        "decided_by_name": (u.full_name if a.decided_by and (u := db.get(User, a.decided_by)) else None),
        # Stated explicitly so a client never infers "automatic" from a missing name.
        "decision_source": "person" if a.decided_by else ("automatic" if a.status in ("passed", "failed") else None),
        "questions": a.version.questions, "answers": a.answers if submitted else {}, "breakdown": a.breakdown if submitted else None,
        "draft_private": not submitted,
        "deliverables": a.version.deliverables, "late": bool(a.deadline_at and a.submitted_at and a.submitted_at > a.deadline_at + service.GRACE),
        # Only the file each answer selected: an upload the expert replaced (perhaps to remove something) stays theirs.
        "files": [{**_file_out(f), "question_id": f.question_id} for f in db.scalars(
            select(AttemptFile).where(AttemptFile.attempt_id == a.id).order_by(AttemptFile.created_at))
            if str((a.answers or {}).get(f.question_id) or "") == str(f.id)] if submitted else [],
        "reference_files": [_file_out(f) for f in authoring.reference_files(db, a.version_id)],
        "grants": [{"reason": g.reason, "at": g.created_at.isoformat()} for g in db.scalars(
            select(AttemptGrant).where(AttemptGrant.expert_id == a.expert_id, AttemptGrant.version_id == a.version_id))],
    }


@router.get("/ops/reviews")
def review_queue(scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Attempts waiting for a decision that count for a project in view (evergreen ones for the talent-pool owner)."""
    rows = queues.attempts_to_review(db, scope)
    return [{k: v for k, v in _attempt_full(db, a).items() if k not in ("questions", "answers", "breakdown")} for a in rows]


@router.get("/ops/attempts/{attempt_id}")
def attempt_detail(attempt_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    return _attempt_full(db, resolve.attempt(db, scope, attempt_id))


@router.post("/ops/attempts/{attempt_id}/review")
def review(attempt_id: uuid.UUID, body: ReviewIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    t = resolve.attempt(db, scope, attempt_id)
    resolve.lock_decision_subject(db, t.expert_id)  # held to commit: no requirement can join after the check
    resolve.check_decide(scope, resolve.decision_projects_of_attempt(db, t), "talent.manage", "Attempt")
    a = service.review_attempt(db, attempt_id, body.outcome, body.final_score, body.reason, scope.user)
    db.commit()
    return _attempt_full(db, a)


# --- Taking an assessment (expert) ----------------------------------------------------------------

def _candidate_view(db: Session, a: AssessmentAttempt) -> dict:
    """Never includes answer keys, rubric guidance or AI breakdowns."""
    decided = a.status in ("passed", "failed")
    feedback = [b.get("feedback") for b in a.breakdown if b.get("feedback")] if decided else []
    return {
        "id": str(a.id), "assessment": a.version.definition.name, "instructions": a.version.instructions,
        "deliverables": a.version.deliverables, "policy": a.version.policy,
        "reference_files": [_file_out(f) for f in authoring.reference_files(db, a.version_id)],
        "files": [{**_file_out(f), "question_id": f.question_id} for f in db.scalars(
            select(AttemptFile).where(AttemptFile.attempt_id == a.id).order_by(AttemptFile.created_at))],
        "status": a.status, "attempt_no": a.attempt_no, "max_attempts": service.attempts_allowed(db, a.expert_id, a.version),
        "started_at": a.started_at.isoformat(), "deadline_at": a.deadline_at.isoformat() if a.deadline_at else None,
        "server_now": clock.now().isoformat(), "questions": candidate_questions(a.version.questions),
        "answers": a.answers, "final_score": a.final_score if decided else None, "passing_score": a.version.passing_score,
        "feedback": feedback, "draft_saved_at": a.draft_saved_at.isoformat() if a.draft_saved_at else None,
        "required_declarations": [d.out() for d in service.required_declarations(db, a)] if a.status == "in_progress" else [],
    }


@router.get("/assessment-requirements/{requirement_id}/policy")
def step_policy(requirement_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    """The rules a candidate acknowledges before starting (permitted tools, confidentiality, adjustments)."""
    req = service._owned_requirement(db, requirement_id, experts.profile_for_user(db, user))
    from app.modules.compliance.service import has_ack

    v = req.version
    return {"assessment": v.definition.name, "version": v.version, "instructions": v.instructions,
            "deliverables": v.deliverables, "policy": v.policy, "policy_text": policy_text(v.policy or {}),
            "acknowledged": has_ack(db, user.id, "assessment_policy", str(v.version), v.id),
            "reference_files": [_file_out(f) for f in authoring.reference_files(db, v.id)]}


@router.post("/assessment-requirements/{requirement_id}/start")
def start(requirement_id: uuid.UUID, body: StartIn | None = None, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    a = service.start_attempt(db, experts.profile_for_user(db, user), requirement_id, user,
                              acknowledge_policy=bool(body and body.acknowledge_policy))
    db.commit()
    return _candidate_view(db, a)


@router.get("/me/attempts/{attempt_id}")
def my_attempt(attempt_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    a = db.get(AssessmentAttempt, attempt_id)
    if a is None or a.expert_id != experts.profile_for_user(db, user).id:
        raise not_found("Attempt")
    return _candidate_view(db, a)


@router.post("/me/attempts/{attempt_id}/files", status_code=201)
async def upload_deliverable(attempt_id: uuid.UUID, question_id: str = Form(...), file: UploadFile = File(...),
                             user: User = Depends(require_expert), db: Session = Depends(get_db)):
    f = service.upload_deliverable(db, experts.profile_for_user(db, user), attempt_id, question_id, file.filename or "file", await file.read())
    db.commit()
    return {**_file_out(f), "question_id": f.question_id}


# --- Pilot reviews (selected domain experts) ---------------------------------------------------------

@router.get("/me/pilot-reviews")
def my_pilots(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = experts.profile_for_user(db, user)
    rows = db.scalars(select(PilotReview).where(PilotReview.expert_id == e.id).order_by(PilotReview.created_at.desc())).all()
    return [{"id": str(r.id), "assessment": r.version.definition.name, "version": r.version.version, "status": r.status,
             "version_status": r.version.status} for r in rows]


@router.get("/me/pilot-reviews/{review_id}")
def my_pilot(review_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    """The full draft (questions, keys and rubric) of the one version this expert was invited to review."""
    r = authoring.my_pilot(db, review_id, experts.profile_for_user(db, user))
    v = r.version
    return {"id": str(r.id), "status": r.status, "assessment": v.definition.name, "version": v.version,
            "version_status": v.status, "instructions": v.instructions, "deliverables": v.deliverables, "policy": v.policy,
            "questions": v.questions, "reference_files": [_file_out(f) for f in authoring.reference_files(db, v.id)],
            "clarity_rating": r.clarity_rating, "difficulty_rating": r.difficulty_rating, "feedback": r.feedback}


@router.post("/me/pilot-reviews/{review_id}")
def submit_pilot(review_id: uuid.UUID, body: PilotFeedbackIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    r = authoring.submit_pilot(db, review_id, experts.profile_for_user(db, user), body.clarity_rating, body.difficulty_rating, body.feedback, user)
    db.commit()
    return {"id": str(r.id), "status": r.status}


@router.put("/me/attempts/{attempt_id}/draft")
def save_draft(attempt_id: uuid.UUID, body: DraftIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    a = service.save_draft(db, experts.profile_for_user(db, user), attempt_id, body.answers)
    db.commit()
    return {"draft_saved_at": a.draft_saved_at.isoformat()}


@router.post("/me/attempts/{attempt_id}/submit")
def submit(attempt_id: uuid.UUID, body: SubmitIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    a = service.submit_attempt(db, experts.profile_for_user(db, user), attempt_id, body.answers, user, body.declarations)
    db.commit()
    db.refresh(a)
    return _candidate_view(db, a)
