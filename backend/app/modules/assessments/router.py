import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import get_db
from app.core.errors import not_found
from app.core.security import require_expert, require_ops
from app.modules.assessments import service
from app.modules.assessments.grading import QUIZ_TYPES, candidate_questions
from app.modules.assessments.models import AssessmentAttempt, AssessmentDefinition, AssessmentVersion
from app.modules.assessments.schemas import AssessmentIn, AssessmentOut, ReviewIn, SubmitIn, VersionIn, VersionSummary
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile

router = APIRouter(prefix="/api/v1", tags=["assessments"])


def _summary(v: AssessmentVersion) -> VersionSummary:
    return VersionSummary(id=v.id, version=v.version, question_count=len(v.questions), passing_score=v.passing_score,
                          max_attempts=v.max_attempts, validity_days=v.validity_days, time_limit_minutes=v.time_limit_minutes,
                          auto_decide=v.auto_decide, created_at=v.created_at)


def _out(d: AssessmentDefinition) -> AssessmentOut:
    return AssessmentOut(id=d.id, name=d.name, description=d.description, kind=d.kind, skill_tags=d.skill_tags,
                         latest=_summary(d.latest) if d.latest else None, versions=[_summary(v) for v in d.versions])


def _kind(v: VersionIn) -> str:
    types = {q.type in QUIZ_TYPES for q in v.questions}
    return "quiz" if types == {True} else "written" if types == {False} else "mixed"


# --- Library (ops) --------------------------------------------------------------------------------

@router.get("/ops/assessments", response_model=list[AssessmentOut])
def library(_: User = Depends(require_ops), db: Session = Depends(get_db)):
    return [_out(d) for d in db.scalars(select(AssessmentDefinition).order_by(AssessmentDefinition.name)).unique()]


@router.post("/ops/assessments", response_model=AssessmentOut, status_code=201)
def create(body: AssessmentIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    d = AssessmentDefinition(name=body.name, description=body.description, kind=_kind(body.version), skill_tags=body.skill_tags, created_by=user.id)
    db.add(d)
    db.flush()
    v = AssessmentVersion(definition_id=d.id, version=1, **body.version.model_dump(mode="json"))
    db.add(v)
    db.flush()
    audit.record(db, actor_id=user.id, entity_type="assessment", entity_id=d.id, action="assessment_created")
    db.commit()
    db.refresh(d)
    return _out(d)


@router.get("/ops/assessments/{definition_id}")
def detail(definition_id: uuid.UUID, _: User = Depends(require_ops), db: Session = Depends(get_db)):
    d = db.get(AssessmentDefinition, definition_id)
    if d is None:
        raise not_found("Assessment")
    return {**_out(d).model_dump(mode="json"),
            "versions_full": [{**_summary(v).model_dump(mode="json"), "instructions": v.instructions, "questions": v.questions} for v in d.versions]}


@router.post("/ops/assessments/{definition_id}/versions", response_model=AssessmentOut, status_code=201)
def new_version(definition_id: uuid.UUID, body: VersionIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    """Versions are immutable: editing publishes a new version. Existing jobs keep the version they reference."""
    d = db.get(AssessmentDefinition, definition_id)
    if d is None:
        raise not_found("Assessment")
    v = AssessmentVersion(definition_id=d.id, version=(d.latest.version + 1) if d.latest else 1, **body.model_dump(mode="json"))
    db.add(v)
    d.kind = _kind(body)
    audit.record(db, actor_id=user.id, entity_type="assessment", entity_id=d.id, action="assessment_versioned", meta={"version": v.version})
    db.commit()
    db.refresh(d)
    return _out(d)


# --- Review queue (ops) ---------------------------------------------------------------------------

def _attempt_full(db: Session, a: AssessmentAttempt) -> dict:
    e = db.get(ExpertProfile, a.expert_id)
    return {
        "id": str(a.id), "expert_id": str(e.id), "expert_name": e.full_name, "assessment": a.version.definition.name,
        "definition_id": str(a.version.definition_id), "version": a.version.version, "attempt_no": a.attempt_no,
        "max_attempts": a.version.max_attempts, "status": a.status, "auto_score": a.auto_score, "final_score": a.final_score,
        "passing_score": a.version.passing_score, "grading_source": a.grading_source, "grading_model": a.grading_model,
        "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None, "decision_reason": a.decision_reason,
        "questions": a.version.questions, "answers": a.answers, "breakdown": a.breakdown,
    }


@router.get("/ops/reviews")
def review_queue(_: User = Depends(require_ops), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(AssessmentAttempt).where(AssessmentAttempt.status.in_(["auto_graded", "awaiting_review", "grading", "grading_failed"]))
        .order_by(AssessmentAttempt.submitted_at)
    ).all()
    return [{k: v for k, v in _attempt_full(db, a).items() if k not in ("questions", "answers", "breakdown")} for a in rows]


@router.get("/ops/attempts/{attempt_id}")
def attempt_detail(attempt_id: uuid.UUID, _: User = Depends(require_ops), db: Session = Depends(get_db)):
    a = db.get(AssessmentAttempt, attempt_id)
    if a is None:
        raise not_found("Attempt")
    return _attempt_full(db, a)


@router.post("/ops/attempts/{attempt_id}/review")
def review(attempt_id: uuid.UUID, body: ReviewIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    a = service.review_attempt(db, attempt_id, body.outcome, body.final_score, body.reason, user)
    db.commit()
    return _attempt_full(db, a)


# --- Taking an assessment (expert) ----------------------------------------------------------------

def _candidate_view(a: AssessmentAttempt) -> dict:
    """Never includes answer keys, rubric guidance or AI breakdowns."""
    decided = a.status in ("passed", "failed")
    feedback = [b.get("feedback") for b in a.breakdown if b.get("feedback")] if decided else []
    return {
        "id": str(a.id), "assessment": a.version.definition.name, "instructions": a.version.instructions,
        "status": a.status, "attempt_no": a.attempt_no, "max_attempts": a.version.max_attempts,
        "started_at": a.started_at.isoformat(), "deadline_at": a.deadline_at.isoformat() if a.deadline_at else None,
        "server_now": clock.now().isoformat(), "questions": candidate_questions(a.version.questions),
        "answers": a.answers, "final_score": a.final_score if decided else None, "passing_score": a.version.passing_score,
        "feedback": feedback,
    }


@router.post("/assessment-requirements/{requirement_id}/start")
def start(requirement_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    a = service.start_attempt(db, experts.profile_for_user(db, user), requirement_id, user)
    db.commit()
    return _candidate_view(a)


@router.get("/me/attempts/{attempt_id}")
def my_attempt(attempt_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    a = db.get(AssessmentAttempt, attempt_id)
    if a is None or a.expert_id != experts.profile_for_user(db, user).id:
        raise not_found("Attempt")
    return _candidate_view(a)


@router.post("/me/attempts/{attempt_id}/submit")
def submit(attempt_id: uuid.UUID, body: SubmitIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    a = service.submit_attempt(db, experts.profile_for_user(db, user), attempt_id, body.answers, user)
    db.commit()
    db.refresh(a)
    return _candidate_view(a)
