import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import not_found
from app.core.security import optional_user
from app.modules.access import resolve
from app.modules.access.scope import Scope, ops_scope
from app.modules.jobs.models import Job
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile
from app.modules.jobs import service
from app.modules.jobs.schemas import JobIn, JobOut

router = APIRouter(prefix="/api/v1", tags=["jobs"])


def _expert_id(db: Session, user: User | None) -> uuid.UUID | None:
    if user is None:
        return None
    return db.scalar(select(ExpertProfile.id).where(ExpertProfile.user_id == user.id))


@router.get("/jobs", response_model=list[JobOut])
def public_jobs(q: str | None = None, job_type: str | None = None, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    eid = _expert_id(db, user)
    jobs = service.list_jobs(db, published_only=True, q=q, job_type=job_type, viewer_expert_id=eid)
    return [service.to_job_out(db, j, expert_id=eid) for j in jobs]


@router.get("/jobs/search-terms")
def search_terms(q: str, job_type: str | None = None, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    """What a search was expanded to (synonyms, typo corrections), so the UI can say 'showing results for …'.
    Computed over jobs this viewer can see only."""
    from sqlalchemy import select as sel

    from app.modules.jobs.models import Job
    from app.modules.jobs.search import expand
    from app.modules.sourcing.access import visible_clause

    base = sel(Job).where(Job.status == "published", visible_clause(_expert_id(db, user)))
    if job_type:
        base = base.where(Job.job_type == job_type)  # same filter as the results, so corrections match them
    return expand(db, q[:200], base)


@router.get("/jobs/{job_id}", response_model=JobOut)
def public_job(job_id: uuid.UUID, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    from app.modules.sourcing import access, service as sourcing

    job = service.get_job(db, job_id)
    if not access.can_view(db, job, user):
        raise not_found("Job")  # same answer for missing, draft and not-visible: no existence leak
    eid = _expert_id(db, user)
    sourcing.mark_viewed(db, job, eid)
    db.commit()
    out = service.to_job_out(db, job, expert_id=eid)
    out.can_manage = _can_manage(db, user, job)
    return out


def _can_manage(db: Session, user: User | None, job: Job) -> bool:
    """Same rule as GET /ops/jobs/{id} (resolve.job), so the public page only links staff to jobs they can open."""
    if user is None or not user.has_role("ops", "admin"):
        return False
    from app.modules.access.scope import load_scope

    scope = load_scope(db, user)
    if job.project_id is None:
        return scope.has("talent.manage")
    return scope.can_access(job.project_id)


@router.get("/ops/jobs", response_model=list[JobOut])
def ops_jobs(status: str | None = None, q: str | None = None, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Jobs of the projects in view; evergreen (platform) jobs too for the talent-pool owner in an All/platform view."""
    jobs = service.list_jobs(db, published_only=False, status=status, q=q,
                             where=scope.where_or_platform(Job.project_id, "talent.manage"))
    return [service.to_job_out(db, j, with_counts=True) for j in jobs]


@router.get("/ops/jobs/{job_id}", response_model=JobOut)
def ops_job(job_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    return service.to_job_out(db, resolve.job(db, scope, job_id), with_counts=True)


def _check_target(scope: Scope, body: JobIn) -> None:
    """A job may only be created for (or moved to) a project the user manages; an evergreen job (no project) is a
    platform resource for the talent-pool owner."""
    scope.check(body.project_id if body.job_type == "project" else None, "talent.manage", "Project")


@router.post("/ops/jobs", response_model=JobOut, status_code=201)
def create(body: JobIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    _check_target(scope, body)
    job = service.create_job(db, body, scope.user)
    db.commit()
    return service.to_job_out(db, job, with_counts=True)


@router.put("/ops/jobs/{job_id}", response_model=JobOut)
def update(job_id: uuid.UUID, body: JobIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    job = resolve.job(db, scope, job_id, lock=True)  # source project checked on the locked row
    _check_target(scope, body)
    job = service.update_job(db, job, body, scope.user)
    db.commit()
    return service.to_job_out(db, job, with_counts=True)


class DraftIn(BaseModel):
    """The job form as it stands (unsaved is fine); only these facts reach the model."""
    model_config = {"extra": "ignore"}
    job_type: str = "evergreen"
    title: str = Field("", max_length=200)
    summary: str = Field("", max_length=400)
    description: str = Field("", max_length=4000)
    requirements: list[str] | str = Field(default_factory=list)  # the editor sends a list; older callers a string
    skills: list[str] = Field(default_factory=list, max_length=30)
    domain: str | None = Field(None, max_length=120)
    pay_min: float | None = None
    pay_max: float | None = None
    pay_unit: str = "hour"
    currency: str = "GBP"
    location: str | None = Field(None, max_length=200)
    weekly_hours: int | str | None = None  # passed to the draft as a fact, unchanged (the form may hold "10–20 h/week")
    assessment_version_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    interview_version_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)

    @field_validator("requirements")
    @classmethod
    def _reqs(cls, v):
        # A legacy free-text string (up to 4,000 characters) is kept whole; list items keep the 500-character limit.
        # Oversized input is rejected rather than truncated, so no fact silently disappears from the draft.
        items = [x for x in ([v] if isinstance(v, str) else [str(x) for x in v]) if x.strip()]
        items = [x.strip() for x in items]
        if len(items) > 30:
            raise ValueError("At most 30 requirements")
        if not isinstance(v, str) and any(len(x) > 500 for x in items):
            raise ValueError("Each requirement can be at most 500 characters")
        if sum(len(x) for x in items) > 4000:
            raise ValueError("Requirements are too long (4,000 characters at most)")
        return items

    @field_validator("weekly_hours")
    @classmethod
    def _hours(cls, v):
        return v[:60] if isinstance(v, str) else v


@router.post("/ops/jobs/draft-description")
def draft_description(body: DraftIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    user = scope.user
    """AI draft of the structured description. Returns a suggestion; nothing is saved."""
    from app.modules.assessments.models import AssessmentVersion
    from app.modules.interviews.models import InterviewVersion
    from app.modules.jobs.drafting import draft

    steps = [v.definition.name for v in (db.get(AssessmentVersion, i) for i in body.assessment_version_ids) if v]
    interviews = [v.definition.name for v in (db.get(InterviewVersion, i) for i in body.interview_version_ids) if v]
    out = draft(db, body.model_dump(mode="json"), steps, interviews, user.id)
    db.commit()  # usage row only
    return out


@router.post("/ops/jobs/{job_id}/{action}", response_model=JobOut)
def change_status(job_id: uuid.UUID, action: str, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    target = {"publish": "published", "close": "closed"}.get(action)
    if target is None:
        raise not_found("Action")
    job = service.set_status(db, resolve.job(db, scope, job_id, lock=True), target, scope.user)
    db.commit()
    return service.to_job_out(db, job, with_counts=True)
