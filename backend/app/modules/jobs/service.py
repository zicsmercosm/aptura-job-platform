import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import DomainError, not_found
from app.core.state import JOB
from app.modules.assessments.models import AssessmentVersion
from app.modules.assessments.service import valid_pass
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.jobs.models import Job, JobAssessment
from app.modules.jobs.schemas import JobIn, JobOut, StepOut
from app.modules.pools.models import TalentPool
from app.modules.projects.models import Project


def get_job(db: Session, job_id: uuid.UUID) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise not_found("Job")
    return job


def _apply_fields(db: Session, job: Job, body: JobIn) -> None:
    if body.project_id and db.get(Project, body.project_id) is None:
        raise not_found("Project")
    if body.pool_id and db.get(TalentPool, body.pool_id) is None:
        raise not_found("Talent pool")
    for field in ("job_type", "project_id", "pool_id", "title", "summary", "description", "requirements", "skills",
                  "domain", "pay_min", "pay_max", "pay_unit", "location", "weekly_hours", "visibility"):
        setattr(job, field, getattr(body, field))
    job.currency = body.currency.upper()
    versions = []
    for vid in body.assessment_version_ids:
        v = db.get(AssessmentVersion, vid)
        if v is None:
            raise not_found("Assessment version")
        if v.status != "published":
            raise DomainError("version_not_published", f"'{v.definition.name}' v{v.version} is a draft; publish it first", 409)
        if vid not in versions:
            versions.append(vid)
    from app.modules.interviews.library import replace_links

    replace_links(db, job, "assessments", "assessment_version_id", versions, lambda v: JobAssessment(assessment_version_id=v))
    if body.interview_version_ids is not None:
        from app.modules.interviews.library import set_job_interviews

        set_job_interviews(db, job, body.interview_version_ids)
    if body.details is not None:
        job.details = body.details.model_dump(mode="json")


def create_job(db: Session, body: JobIn, actor: User) -> Job:
    job = Job(created_by=actor.id, status="draft")
    _apply_fields(db, job, body)
    db.add(job)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="job", entity_id=job.id, action="job_created", to_state="draft")
    return job


def update_job(db: Session, job: Job, body: JobIn, actor: User) -> Job:
    from app.core.db import get_locked
    from app.modules.applications.models import Application

    # The job-row lock that apply, publish and the interview transition take: the application count, the status and
    # the review flag below are read, and the links written, against state no concurrent writer can change meanwhile.
    job = get_locked(db, Job, job.id)

    has_apps = db.scalar(select(func.count()).where(Application.job_id == job.id))
    old_steps = [a.assessment_version_id for a in job.assessments]
    if has_apps and old_steps != body.assessment_version_ids:
        raise DomainError("steps_locked", "Assessment steps can't change once people have applied. Close this job and publish a new one.", 409)
    old_interviews = [i.interview_version_id for i in job.interviews]
    if (has_apps and body.interview_version_ids is not None
            and list(dict.fromkeys(body.interview_version_ids)) != old_interviews):
        raise DomainError("use_interview_transition", "People have applied to this job, so its interviews change only "
                          "through the interview library's 'Use on jobs and projects' step, with a reason.", 409)
    details = body.details.model_dump(mode="json") if body.details is not None else (job.details or {})
    if job.status == "published" and details.get("ai_assisted") and not details.get("human_reviewed"):
        raise DomainError("ai_draft_unreviewed", "This job is live. Review the AI-drafted description and tick "
                          "'I have reviewed this description' before saving it.", 409)
    _apply_fields(db, job, body)
    new_interviews = [i.interview_version_id for i in job.interviews]
    meta = None
    if old_interviews != new_interviews:
        meta = {"interviews": {"from": [str(x) for x in old_interviews], "to": [str(x) for x in new_interviews]}}
    audit.record(db, actor_id=actor.id, entity_type="job", entity_id=job.id, action="job_updated", meta=meta)
    return job


def set_status(db: Session, job: Job, target: str, actor: User) -> Job:
    from app.core.db import get_locked

    job = get_locked(db, Job, job.id)  # serialised with update_job, so publish checks the description that is saved
    JOB.assert_can(job.status, target)
    if target == "published" and job.job_type == "project" and job.project and job.project.status == "closed":
        raise DomainError("project_closed", "The linked project is closed", 409)
    if target == "published" and (job.details or {}).get("ai_assisted") and not (job.details or {}).get("human_reviewed"):
        raise DomainError("ai_draft_unreviewed", "This description includes AI-drafted text. Review it and tick "
                          "'I have reviewed this description' before publishing.", 409)
    previous = job.status
    job.status = target
    if target == "published" and job.published_at is None:
        job.published_at = clock.now()
    audit.record(db, actor_id=actor.id, entity_type="job", entity_id=job.id, action=f"job_{target}", from_state=previous, to_state=target)
    return job


def list_jobs(db: Session, *, published_only: bool, q: str | None = None, job_type: str | None = None, status: str | None = None,
              viewer_expert_id: uuid.UUID | None = None, where=None) -> list[Job]:
    """published_only=True is the public/expert listing: it also applies visibility for the viewer (None = guest).
    `where` narrows an ops listing to the caller's project scope."""
    stmt = select(Job).order_by(Job.published_at.desc().nulls_last(), Job.created_at.desc())
    if where is not None:
        stmt = stmt.where(where)
    if published_only:
        from app.modules.sourcing.access import visible_clause

        stmt = stmt.where(Job.status == "published", visible_clause(viewer_expert_id))
    elif status:
        stmt = stmt.where(Job.status == status)
    if job_type:
        stmt = stmt.where(Job.job_type == job_type)
    if q and q.strip():
        from app.modules.jobs.search import search

        return search(db, stmt, q.strip()[:200])[0]
    return list(db.scalars(stmt).unique())


def to_job_out(db: Session, job: Job, *, expert_id: uuid.UUID | None = None, with_counts: bool = False) -> JobOut:
    from app.modules.interviews.library import steps_out

    from app.modules.applications.models import Application

    steps = []
    for ja in job.assessments:
        v = db.get(AssessmentVersion, ja.assessment_version_id)
        steps.append(
            StepOut(
                version_id=v.id, assessment_id=v.definition_id, name=v.definition.name, kind=v.definition.kind,
                version=v.version, question_count=len(v.questions), time_limit_minutes=v.time_limit_minutes,
                passing_score=v.passing_score, max_attempts=v.max_attempts,
                carried_over=bool(expert_id and valid_pass(db, expert_id, v.id)),
            )
        )
    my_app = None
    if expert_id:
        app = db.scalar(select(Application).where(Application.job_id == job.id, Application.expert_id == expert_id))
        if app:
            my_app = {"id": str(app.id), "status": app.status}
    count = None
    if with_counts:
        count = db.scalar(select(func.count()).where(Application.job_id == job.id)) or 0
    return JobOut(
        id=job.id, job_type=job.job_type, project_id=job.project_id,
        project_name=job.project.name if job.project else None, pool_id=job.pool_id,
        pool_name=job.pool.name if job.pool else None, title=job.title, summary=job.summary,
        description=job.description, requirements=job.requirements, skills=job.skills, domain=job.domain,
        pay_min=job.pay_min, pay_max=job.pay_max, pay_unit=job.pay_unit, currency=job.currency,
        location=job.location, weekly_hours=job.weekly_hours, status=job.status, visibility=job.visibility, published_at=job.published_at,
        steps=steps, applicant_count=count, my_application=my_app,
        interview_steps=steps_out(db, job.interviews, expert_id),
        details=job.details or {},
    )
