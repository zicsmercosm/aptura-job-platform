"""Talent pool search for the next project: skills, domains, scores, past projects, readiness."""
import uuid

from sqlalchemy import and_, any_, exists, func, literal, or_, select
from sqlalchemy.orm import Session

from app.core import clock

from app.modules.assessments.models import AssessmentAttempt, AssessmentVersion
from app.modules.experts.models import ExpertDomain, ExpertProfile, ExpertSkill, IntegritySignal, Skill
from app.modules.onboarding.service import readiness
from app.modules.pools.models import PoolMembership, TalentPool
from app.modules.projects.models import Project, ProjectMembership


def search(
    db: Session,
    *,
    q: str | None = None,
    skills: list[str] | None = None,
    domain: str | None = None,
    assessment_id: uuid.UUID | None = None,
    min_score: int | None = None,
    past_project_id: uuid.UUID | None = None,
    pool_id: uuid.UUID | None = None,
    ready_only: bool = False,
    limit: int = 100,
    scope=None,
) -> list[dict]:
    stmt = select(ExpertProfile)
    order = [ExpertProfile.full_name]
    if q and q.strip():
        tsq = func.websearch_to_tsquery("english", q)
        stmt = stmt.where(or_(ExpertProfile.search_tsv.op("@@")(tsq), ExpertProfile.full_name.ilike(f"%{q.strip()}%")))
        order = [func.ts_rank(ExpertProfile.search_tsv, tsq).desc(), ExpertProfile.full_name]
    for s in skills or []:
        stmt = stmt.where(exists().where(and_(
            ExpertSkill.expert_id == ExpertProfile.id, ExpertSkill.skill_id == Skill.id,
            or_(func.lower(Skill.name) == s.strip().lower(), literal(s.strip().lower()) == any_(Skill.aliases)),
        )))
    if domain:
        stmt = stmt.where(exists().where(and_(ExpertDomain.expert_id == ExpertProfile.id, ExpertDomain.domain.ilike(f"%{domain.strip()}%"))))
    if assessment_id or min_score is not None:
        # Only passes that are still valid count: an expired pass can't satisfy a current minimum score.
        cond = [AssessmentAttempt.expert_id == ExpertProfile.id, AssessmentAttempt.status == "passed",
                AssessmentAttempt.valid_until > clock.now()]
        if assessment_id:
            cond += [AssessmentAttempt.version_id == AssessmentVersion.id, AssessmentVersion.definition_id == assessment_id]
        if min_score is not None:
            cond.append(AssessmentAttempt.final_score >= min_score)
        stmt = stmt.where(exists().where(and_(*cond)))
    if past_project_id:
        stmt = stmt.where(exists().where(and_(
            ProjectMembership.expert_id == ExpertProfile.id, ProjectMembership.project_id == past_project_id,
            ProjectMembership.status.in_(["assigned", "completed", "removed"]),
        )))
    if pool_id:
        stmt = stmt.where(exists().where(and_(PoolMembership.expert_id == ExpertProfile.id, PoolMembership.pool_id == pool_id)))
    experts = db.scalars(stmt.order_by(*order).limit(limit)).all()
    out = [summarise(db, e, scope) for e in experts]
    if ready_only:
        out = [e for e in out if e["readiness"] == "ready_to_staff"]
    return out


GENERIC_BLOCKERS = {"offer_not_accepted": "Platform offer not accepted yet",
                    "identity_not_verified": "Identity verification not complete",
                    "msa_not_signed": "Services agreement not signed"}


def summarise(db: Session, e: ExpertProfile, scope=None) -> dict:
    """A candidate summary. With a scope that isn't the talent-pool owner's, other projects are counted but not
    named, and integrity flags (platform reviews) are left out."""
    scores = db.execute(
        select(AssessmentAttempt.final_score, AssessmentAttempt.status, AssessmentVersion.definition_id)
        .join(AssessmentVersion, AssessmentVersion.id == AssessmentAttempt.version_id)
        .where(AssessmentAttempt.expert_id == e.id, AssessmentAttempt.status.in_(["passed", "failed"]))
        .order_by(AssessmentAttempt.final_score.desc())
    ).all()
    from app.modules.assessments.models import AssessmentDefinition

    names = dict(db.execute(select(AssessmentDefinition.id, AssessmentDefinition.name)).all())
    pools = db.scalars(select(TalentPool.name).join(PoolMembership, PoolMembership.pool_id == TalentPool.id).where(PoolMembership.expert_id == e.id)).all()
    flags = db.scalar(select(func.count()).where(IntegritySignal.expert_id == e.id, IntegritySignal.status == "open")) or 0
    r = readiness(db, e.id)
    full = scope is None or scope.has("talent.manage")
    projects = db.execute(
        select(Project.id, Project.name, ProjectMembership.status).join(Project, Project.id == ProjectMembership.project_id)
        .where(ProjectMembership.expert_id == e.id, ProjectMembership.status.in_(["assigned", "completed", "removed"]))
    ).all()
    named = [{"name": n, "status": st} for pid, n, st in projects if full or scope.can_access(pid)]
    hidden = len(projects) - len(named)
    return {
        "id": str(e.id),
        "full_name": e.full_name,
        "headline": e.headline,
        "years_experience": e.years_experience,
        "country": e.country,
        "skills": [s.skill.name for s in e.skills],
        "domains": [d.domain for d in e.domains],
        "profile_confirmed": e.profile_confirmed_at is not None,
        "scores": [{"assessment": names.get(d), "score": s, "status": st} for s, st, d in scores[:4]],
        "projects": named,
        "other_engagements": hidden,
        "pools": list(pools),
        "readiness": "ready_to_staff" if r.ready else "qualified_not_ready",
        # Outside the talent-pool owner's view, a blocker says only which step is outstanding: never an identity
        # review's reason (or any other review detail).
        "readiness_blockers": [b.message if full else GENERIC_BLOCKERS.get(b.code, "A platform onboarding step is outstanding")
                               for b in r.blockers],
        "open_flags": flags if full else None,
    }
