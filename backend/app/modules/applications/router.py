import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import not_found
from app.core.security import require_expert
from app.modules.access import resolve
from app.modules.access.scope import Scope, ops_scope
from app.modules.applications import service
from app.modules.applications.models import Application
from app.modules.assessments.models import AssessmentAttempt
from app.modules.assessments.service import _still_valid, attempts_used, valid_pass, attempts_allowed
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile, IntegritySignal
from app.modules.onboarding.service import readiness

router = APIRouter(prefix="/api/v1", tags=["applications"])


class ApplyIn(BaseModel):
    cover_note: str = Field("", max_length=2000)
    ref: str | None = Field(None, max_length=64)  # campaign/referral code; attribution only, never access


class DecisionIn(BaseModel):
    decision: Literal["accept", "reject", "reopen"]
    reason: str | None = Field(None, max_length=2000)


class StepOut(BaseModel):
    requirement_id: uuid.UUID
    version_id: uuid.UUID
    name: str
    kind: str
    status: str
    carried_over: bool
    attempts_used: int
    max_attempts: int
    time_limit_minutes: int | None
    passing_score: int
    latest_attempt: dict | None


class ApplicationOut(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    job_title: str
    job_type: str
    status: str
    submitted_at: datetime
    decision_reason: str | None
    steps: list[StepOut]
    interview_steps: list[dict] = []


def _steps(db: Session, app: Application, ops_view: bool = False) -> list[StepOut]:
    out = []
    for r in app.requirements:
        status = r.status
        if status == "satisfied" and not _still_valid(db, r) and valid_pass(db, app.expert_id, r.version_id) is None:
            status = "expired"  # the expert can retake it from the application page; acceptance is blocked meanwhile
        # Show the pass behind a satisfied step; otherwise the newest attempt, so a retake in progress (possibly
        # started through a sibling step on the same version) can be resumed from here.
        latest = db.get(AssessmentAttempt, r.satisfying_attempt_id) if r.satisfying_attempt_id and status == "satisfied" else None
        latest = latest or db.scalar(
            select(AssessmentAttempt).where(AssessmentAttempt.expert_id == app.expert_id, AssessmentAttempt.version_id == r.version_id)
            .order_by(AssessmentAttempt.attempt_no.desc()).limit(1)
        )
        la = None
        if latest:
            la = {"id": str(latest.id), "status": latest.status, "attempt_no": latest.attempt_no,
                  "final_score": latest.final_score if latest.status in ("passed", "failed") or ops_view else None}
            if ops_view:
                la.update({"auto_score": latest.auto_score, "grading_source": latest.grading_source})
        out.append(StepOut(
            requirement_id=r.id, version_id=r.version_id, name=r.version.definition.name, kind=r.version.definition.kind,
            status=status, carried_over=r.carried_over, attempts_used=attempts_used(db, app.expert_id, r.version_id),
            max_attempts=attempts_allowed(db, app.expert_id, r.version), time_limit_minutes=r.version.time_limit_minutes,
            passing_score=r.version.passing_score, latest_attempt=la,
        ))
    return out


def to_out(db: Session, app: Application, ops_view: bool = False) -> ApplicationOut:
    return ApplicationOut(id=app.id, job_id=app.job_id, job_title=app.job.title, job_type=app.job.job_type, status=app.status,
                          submitted_at=app.submitted_at, decision_reason=app.decision_reason, steps=_steps(db, app, ops_view),
                          interview_steps=_interview_steps(db, app))


def _interview_steps(db: Session, app: Application) -> list[dict]:
    from app.modules.interviews import library

    return [library.requirement_out(db, r, app.expert_id) for r in library.requirements_for(db, application_id=app.id)]


@router.post("/jobs/{job_id}/apply", response_model=ApplicationOut, status_code=201)
def apply(job_id: uuid.UUID, body: ApplyIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    app = service.apply(db, experts.profile_for_user(db, user), job_id, body.cover_note, user, body.ref)
    db.commit()
    return to_out(db, app)


@router.get("/me/applications", response_model=list[ApplicationOut])
def my_applications(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    p = experts.profile_for_user(db, user)
    apps = db.scalars(select(Application).where(Application.expert_id == p.id).order_by(Application.submitted_at.desc())).all()
    return [to_out(db, a) for a in apps]


@router.get("/me/applications/{app_id}", response_model=ApplicationOut)
def my_application(app_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    app = db.get(Application, app_id)
    if app is None or app.expert_id != experts.profile_for_user(db, user).id:
        raise not_found("Application")
    return to_out(db, app)


@router.post("/me/applications/{app_id}/withdraw", response_model=ApplicationOut)
def withdraw(app_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    app = service.withdraw(db, experts.profile_for_user(db, user), app_id, user)
    db.commit()
    return to_out(db, app)


@router.get("/ops/jobs/{job_id}/applications")
def applicants(job_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Applicants with parsed profile, CV analysis, step scores and onboarding readiness (job's project only)."""
    resolve.job(db, scope, job_id)
    apps = db.scalars(select(Application).where(Application.job_id == job_id).order_by(Application.submitted_at.desc())).all()
    out = []
    for a in apps:
        e = db.get(ExpertProfile, a.expert_id)
        r = readiness(db, e.id)
        flags = db.scalar(select(IntegritySignal.id).where(IntegritySignal.expert_id == e.id, IntegritySignal.status == "open").limit(1))
        out.append({
            "application": to_out(db, a, ops_view=True).model_dump(mode="json"),
            "expert": experts.to_profile_out(db, e, include_analysis=True).model_dump(mode="json"),
            "readiness": {"ready": r.ready, "offer": r.offer, "identity": r.identity, "msa": r.msa},
            "has_integrity_flags": bool(flags),
        })
    return out


@router.post("/ops/applications/{app_id}/decision", response_model=ApplicationOut)
def decide(app_id: uuid.UUID, body: DecisionIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.application(db, scope, app_id, lock_job=True)
    app = service.decide(db, app_id, body.decision, body.reason, scope.user)
    db.commit()
    return to_out(db, app, ops_view=True)
