"""Explainable, deterministic expert-to-project ranking.

fit      = sum(weight * score) / sum(weights of KNOWN features)
coverage = sum(weights of KNOWN features) / sum(all weights)

Missing data is 'unknown', never zero. Mandatory requirements are guards, not points: each expert is
`eligible` (verified), `unknown` (can't be verified yet) or `ineligible`, using the same rules as assignment.
Semantic similarity is used only when both vectors are current: same embedding space as the configured embedder,
computed from the current project text and the current profile version.
No names, contact details, demographics or speech metrics are used."""
import math
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.modules.assessments.models import AssessmentAttempt, AssessmentDefinition, AssessmentVersion
from app.integrations.ai import get_embedder
from app.modules.experts.cv import content_hash, professional_text
from app.modules.experts.models import ExpertEmbedding, ExpertProfile
from app.modules.intelligence.eligibility import evaluate, skill_index
from app.modules.onboarding.service import readiness
from app.modules.projects.models import Project, ProjectMembership

POLICY_VERSION = "match-v3"
WEIGHTS = {"skills": 35, "domain": 25, "assessments": 20, "experience": 15, "past_performance": 5}
# Named weightings ops can pick. Each is still: fit over KNOWN features only, coverage shown, guards unchanged.
PRESETS: dict[str, dict] = {
    "balanced": {"label": "Balanced", "weights": WEIGHTS,
                 "description": "The default mix of skills, domain, assessments, experience and past performance."},
    "skills_first": {"label": "Skills first", "weights": {"skills": 50, "domain": 20, "assessments": 15, "experience": 10, "past_performance": 5},
                     "description": "For well-specified tasks where named skills matter most."},
    "quality_first": {"label": "Quality first", "weights": {"skills": 20, "domain": 15, "assessments": 35, "experience": 10, "past_performance": 20},
                      "description": "Leans on assessment scores and ratings from completed projects."},
    "experience_first": {"label": "Experience first", "weights": {"skills": 25, "domain": 20, "assessments": 15, "experience": 35, "past_performance": 5},
                         "description": "For senior reviewing or judgement-heavy work."},
}
SORTS = ("fit", "coverage", "spare_hours", "experience", "name")


def resolve_weights(preset: str | None, custom: dict | None) -> tuple[str, dict[str, int]]:
    """Custom weights: integers 0-100 for known features only, at least one above zero. A zero weight leaves the
    feature out of both fit and coverage."""
    from app.core.errors import DomainError

    if custom:
        bad = [k for k in custom if k not in WEIGHTS]
        if bad:
            raise DomainError("invalid_weights", f"Unknown ranking features: {', '.join(bad)}. Use {', '.join(WEIGHTS)}", 422)
        w = {k: custom.get(k, 0) for k in WEIGHTS}
        if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 or v > 100 for v in w.values()) or not any(w.values()):
            raise DomainError("invalid_weights", "Weights are whole numbers from 0 to 100, and at least one is above 0", 422)
        return "custom", w
    key = preset or "balanced"
    if key not in PRESETS:
        raise DomainError("invalid_preset", f"Unknown preset. Use one of: {', '.join(PRESETS)}", 422)
    return key, dict(PRESETS[key]["weights"])
LABELS = {
    "skills": "Required/preferred skills",
    "domain": "Domain relevance",
    "assessments": "Relevant assessment scores",
    "experience": "Relevant experience",
    "past_performance": "Past project performance",
}


@dataclass
class Reason:
    kind: str  # positive | negative | neutral
    text: str


@dataclass
class MatchResult:
    expert_id: uuid.UUID
    name: str
    headline: str | None
    eligible: bool  # verified eligible; see `eligibility` for unknown vs ineligible
    eligibility: str  # eligible | unknown | ineligible
    fit: float | None
    coverage: float
    features: dict[str, float | None]
    reasons: list[Reason] = field(default_factory=list)
    readiness: str = "qualified_not_ready"
    readiness_blockers: list[str] = field(default_factory=list)
    low_evidence: bool = False


def _cos(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def _norm(s: str) -> str:
    return s.strip().lower()


def current_project_vector(project: Project) -> list[float] | None:
    """The project's embedding, only if it is in the configured space and was computed from the current text."""
    if project.embedding is None or project.embedding_model != get_embedder().space_id:
        return None
    from app.modules.projects.service import project_text

    if project.embedding_content_hash != content_hash(project_text(project)):
        return None
    return project.embedding


def score_expert(db: Session, project: Project, expert: ExpertProfile, embedding: list[float] | None,
                 project_vector: list[float] | None = None, weights: dict[str, int] | None = None) -> MatchResult:
    weights = weights or WEIGHTS
    reasons: list[Reason] = []
    features: dict[str, float | None] = dict.fromkeys(WEIGHTS)
    skill_names = skill_index(expert)

    # Guards (shared with assignment) ---------------------------------------------------------------
    elig = evaluate(project, expert)
    for b in elig.blockers:
        reasons.append(Reason("neutral" if b.code == "experience_unverified" else "negative", b.message))

    # Skills -------------------------------------------------------------------------------------
    wanted = [(s, 1.0) for s in project.mandatory_skills] + [(s, 0.5) for s in project.preferred_skills if s not in project.mandatory_skills]
    if wanted:
        total = sum(w for _, w in wanted)
        got = [(s, w) for s, w in wanted if _norm(s) in skill_names]
        features["skills"] = 100 * sum(w for _, w in got) / total
        if got:
            ev = skill_names[_norm(got[0][0])].evidence
            reasons.append(Reason("positive", f"Matches {len(got)}/{len(wanted)} wanted skills ({', '.join(s for s, _ in got)})"
                                  + (f'. CV: "{ev[:90]}"' if ev else "")))
        missing_pref = [s for s, w in wanted if w < 1 and _norm(s) not in skill_names]
        if missing_pref:
            reasons.append(Reason("neutral", f"No evidence of: {', '.join(missing_pref)}"))

    # Domain / semantic --------------------------------------------------------------------------
    parts = []
    if project.domains:
        mine = [_norm(d.domain) for d in expert.domains]
        hits = [d for d in project.domains if any(_norm(d) in m or m in _norm(d) for m in mine)]
        parts.append(100 * len(hits) / len(project.domains))
        if hits:
            reasons.append(Reason("positive", f"Domain match: {', '.join(hits)}"))
        else:
            reasons.append(Reason("negative", f"No documented experience in {', '.join(project.domains)}"))
    if embedding is not None and project_vector is not None:
        sim = _cos(embedding, project_vector)
        parts.append(max(0.0, min(100.0, 100 * (sim - 0.1) / 0.6)))
    if parts:
        features["domain"] = sum(parts) / len(parts)

    # Assessments --------------------------------------------------------------------------------
    tags = {_norm(t) for t in [*project.mandatory_skills, *project.preferred_skills, *project.domains]}
    project_versions = {pa.assessment_version_id for pa in project.assessments}
    rows = db.execute(
        select(AssessmentAttempt, AssessmentDefinition.name, AssessmentDefinition.skill_tags, AssessmentVersion.version)
        .join(AssessmentVersion, AssessmentVersion.id == AssessmentAttempt.version_id)
        .join(AssessmentDefinition, AssessmentDefinition.id == AssessmentVersion.definition_id)
        .where(AssessmentAttempt.expert_id == expert.id, AssessmentAttempt.status.in_(["passed", "failed"]))
    ).all()
    relevant = [
        (a, name, ver) for a, name, skill_tags, ver in rows
        if (a.version_id in project_versions or tags & {_norm(t) for t in skill_tags})
        and (a.status == "failed" or (a.valid_until and a.valid_until > clock.now()))
    ]
    if relevant:
        best = max(relevant, key=lambda r: r[0].final_score or 0)
        features["assessments"] = float(best[0].final_score or 0)
        kind = "positive" if best[0].status == "passed" else "negative"
        reasons.append(Reason(kind, f"{'Passed' if kind == 'positive' else 'Did not pass'} '{best[1]}' v{best[2]} with {best[0].final_score}%"))

    # Experience ---------------------------------------------------------------------------------
    if expert.years_experience is not None:
        target = max(project.min_years_experience or 5, 1) * 2
        features["experience"] = min(100.0, 100 * expert.years_experience / target)
        if expert.years_experience >= (project.min_years_experience or 0):
            reasons.append(Reason("positive", f"{expert.years_experience} years of professional experience"))

    # Past performance (ratings on completed projects only; removal is not a performance score) --
    ratings = db.scalars(
        select(ProjectMembership.ops_rating).where(
            ProjectMembership.expert_id == expert.id, ProjectMembership.status == "completed", ProjectMembership.ops_rating.is_not(None)
        )
    ).all()
    if ratings:
        features["past_performance"] = 20 * sum(ratings) / len(ratings)
        reasons.append(Reason("positive" if features["past_performance"] >= 70 else "neutral",
                              f"Average rating {sum(ratings) / len(ratings):.1f}/5 across {len(ratings)} completed project(s)"))

    active = {k: w for k, w in weights.items() if w > 0}
    known = {k: v for k, v in features.items() if v is not None and k in active}
    known_weight = sum(active[k] for k in known)
    fit = round(sum(active[k] * v for k, v in known.items()) / known_weight, 1) if known_weight else None
    coverage = round(known_weight / sum(active.values()), 2)
    unknown = [LABELS[k] for k, v in features.items() if v is None and k in active]
    if unknown:
        reasons.append(Reason("neutral", f"Not enough data on: {', '.join(unknown).lower()}"))

    r = readiness(db, expert.id)
    return MatchResult(
        expert_id=expert.id, name=expert.full_name, headline=expert.headline, eligible=elig.eligible, eligibility=elig.status,
        fit=fit, coverage=coverage,
        features={k: (round(v, 1) if v is not None else None) for k, v in features.items()}, reasons=reasons,
        readiness="ready_to_staff" if r.ready else "qualified_not_ready", readiness_blockers=[b.message for b in r.blockers],
        low_evidence=coverage < 0.6,
    )


def rank(db: Session, project: Project, min_coverage: float = 0.0, limit: int | None = 50,
         weights: dict[str, int] | None = None) -> list[MatchResult]:
    active = select(ProjectMembership.expert_id).where(
        ProjectMembership.project_id == project.id,
        ProjectMembership.status.in_(["invited", "requirements_pending", "ready", "assigned"]),
    )
    experts = db.scalars(
        select(ExpertProfile).where(ExpertProfile.profile_confirmed_at.is_not(None), ExpertProfile.id.not_in(active))
    ).all()
    project_vector = current_project_vector(project)
    emb: dict = {}
    if project_vector is not None:
        # Only vectors from the same space, for the expert's current profile version and content.
        rows = db.execute(
            select(ExpertEmbedding.expert_id, ExpertEmbedding.embedding, ExpertEmbedding.profile_version, ExpertEmbedding.content_hash)
            .where(ExpertEmbedding.model_id == project.embedding_model)
        ).all()
        by_id = {e.id: e for e in experts}
        for expert_id, vec, version, digest in rows:
            e = by_id.get(expert_id)
            if e is not None and version == e.profile_version and digest == content_hash(professional_text(e)):
                emb[expert_id] = vec
    results = [score_expert(db, project, e, emb.get(e.id), project_vector, weights) for e in experts]
    results = [r for r in results if r.coverage >= min_coverage]
    results.sort(key=lambda r: (r.name.lower(), str(r.expert_id)))  # stable tie-break before the main order
    results.sort(key=lambda r: (ELIGIBILITY_ORDER[r.eligibility], r.fit or 0, r.coverage), reverse=True)
    return results[:limit] if limit else results


ELIGIBILITY_ORDER = {"eligible": 2, "unknown": 1, "ineligible": 0}


@dataclass
class Filters:
    eligibility: tuple[str, ...] = ()  # empty: all
    ready_only: bool = False
    min_fit: float | None = None
    min_coverage: float = 0.0
    skills: tuple[str, ...] = ()  # every one required (aliases count)
    min_spare_hours: float | None = None  # next operational week, confirmed or indicative
    min_spare_tasks: int | None = None  # task-based projects: tasks that surely fit (at the slowest expected pace)
    availability_confirmed: bool = False
    qualified: bool = False  # holds a valid (unexpired) pass for every assessment the project requires
    hide_low_evidence: bool = False


def availability(db: Session, expert: ExpertProfile, week, project: Project | None = None) -> dict:
    """Spare time next week (confirmed, else indicative). On a task-based project also the expected tasks that fit,
    as a range from the project's minutes per task (an estimate; pay is per accepted task)."""
    from app.modules.workforce import interest

    pot = interest.potential(db, expert, week)
    spare = pot["confirmed_spare_minutes"] if pot["confirmed"] else pot["indicative_spare_minutes"]
    return {"week_start": week.isoformat(), "confirmed": pot["confirmed"],
            "spare_minutes": spare, "spare_tasks": interest.spare_tasks(project, pot) if project is not None else None, "basis": "confirmed" if pot["confirmed"] else (pot["indicative_basis"] or "unknown"),
            "committed_minutes": pot["committed_minutes"], "reserved_minutes": pot["reserved_minutes"]}


def qualifications(db: Session, project: Project, expert_id: uuid.UUID) -> list[dict]:
    """The project's required assessment versions and this expert's standing on each; an expired pass is 'expired'."""
    out = []
    now = clock.now()
    for pa in project.assessments:
        passes = db.scalars(select(AssessmentAttempt).where(AssessmentAttempt.expert_id == expert_id,
                                                            AssessmentAttempt.version_id == pa.assessment_version_id,
                                                            AssessmentAttempt.status == "passed")
                            .order_by(AssessmentAttempt.submitted_at.desc())).all()
        # A valid pass counts even when a newer pass has expired (an older attempt can be passed later on review).
        valid = next((a for a in passes if a.valid_until is None or a.valid_until > now), None)
        a = valid or (passes[0] if passes else None)
        state = "missing" if a is None else ("valid" if valid is not None else "expired")
        v = db.get(AssessmentVersion, pa.assessment_version_id)
        out.append({"assessment": f"{v.definition.name} v{v.version}" if v else None, "state": state,
                    "valid_until": a.valid_until.isoformat() if a and a.valid_until else None})
    return out


def rank_page(db: Session, project: Project, *, preset: str | None = None, weights: dict | None = None,
              filters: Filters | None = None, sort: str = "fit", descending: bool = True, page: int = 1,
              page_size: int = 25) -> dict:
    from app.core.errors import DomainError
    from app.modules.workforce import calendar

    f = filters or Filters()
    if sort not in SORTS:
        raise DomainError("invalid_sort", f"Sort by one of: {', '.join(SORTS)}", 422)
    if any(x not in ELIGIBILITY_ORDER for x in f.eligibility):
        raise DomainError("invalid_filter", "eligibility is eligible, unknown or ineligible", 422)
    if f.min_spare_tasks is not None and project.pay_basis != "task":
        raise DomainError("not_task_based", "Filter by spare tasks only on a task-based project", 422)
    page, page_size = max(1, page), max(1, min(100, page_size))
    name, w = resolve_weights(preset, weights)
    results = rank(db, project, min_coverage=f.min_coverage, limit=None, weights=w)
    week = calendar.next_week()
    experts = {e.id: e for e in db.scalars(select(ExpertProfile).where(ExpertProfile.id.in_([r.expert_id for r in results] or [uuid.uuid4()])))}
    wanted = [_norm(s) for s in f.skills]
    avail: dict = {}

    def av(r):
        if r.expert_id not in avail:
            avail[r.expert_id] = availability(db, experts[r.expert_id], week, project)
        return avail[r.expert_id]

    def keep(r) -> bool:
        if f.eligibility and r.eligibility not in f.eligibility:
            return False
        if f.ready_only and r.readiness != "ready_to_staff":
            return False
        if f.min_fit is not None and (r.fit is None or r.fit < f.min_fit):
            return False
        if f.hide_low_evidence and r.low_evidence:
            return False
        if wanted and not all(s in skill_index(experts[r.expert_id]) for s in wanted):
            return False
        if f.availability_confirmed and not av(r)["confirmed"]:
            return False
        if f.min_spare_tasks is not None and (av(r)["spare_tasks"] is None or av(r)["spare_tasks"]["min"] < f.min_spare_tasks):
            return False
        if f.min_spare_hours is not None and (av(r)["spare_minutes"] is None or av(r)["spare_minutes"] < f.min_spare_hours * 60):
            return False
        if f.qualified and any(q["state"] != "valid" for q in qualifications(db, project, r.expert_id)):
            return False
        return True

    rows = [r for r in results if keep(r)]
    if sort == "name":
        rows.sort(key=lambda r: (r.name.lower(), str(r.expert_id)), reverse=descending)
    elif sort != "fit":
        # Unknown values sort last whichever direction is chosen; they never count as zero.
        def val(r):  # only the requested key: availability is read only when sorting by spare hours
            if sort == "coverage":
                return r.coverage
            if sort == "experience":
                return experts[r.expert_id].years_experience
            return av(r)["spare_minutes"]
        known = sorted([r for r in rows if val(r) is not None], key=val, reverse=descending)
        rows = known + [r for r in rows if val(r) is None]
    elif not descending:
        # Eligibility groups keep their order in both directions; within a group, lowest fit first and unknown last.
        rows.sort(key=lambda r: (-ELIGIBILITY_ORDER[r.eligibility], r.fit is None, r.fit or 0, r.coverage))
    total = len(rows)
    chunk = rows[(page - 1) * page_size: page * page_size]
    return {"preset": name, "weights": w, "total": total, "page": page, "page_size": page_size,
            "pages": (total + page_size - 1) // page_size, "week_start": week.isoformat(),
            "results": [(r, av(r)) for r in chunk]}


def compare(db: Session, project: Project, expert_ids: list[uuid.UUID], preset: str | None = None,
            weights: dict | None = None) -> dict:
    """Side by side (2-4 experts): the same deterministic features, reasons, guards, readiness, qualifications and
    next-week availability. No contact details, documents or other projects' names."""
    from app.core.errors import DomainError, not_found
    from app.modules.workforce import calendar

    ids = list(dict.fromkeys(expert_ids))
    if not 2 <= len(ids) <= 4:
        raise DomainError("invalid_comparison", "Compare between 2 and 4 experts", 422)
    name, w = resolve_weights(preset, weights)
    vector = current_project_vector(project)
    week = calendar.next_week()
    out = []
    for eid in ids:
        e = db.get(ExpertProfile, eid)
        if e is None or e.profile_confirmed_at is None:
            raise not_found("Expert")
        emb = db.scalar(select(ExpertEmbedding.embedding).where(ExpertEmbedding.expert_id == eid,
                                                                ExpertEmbedding.model_id == project.embedding_model,
                                                                ExpertEmbedding.profile_version == e.profile_version,
                                                                ExpertEmbedding.content_hash == content_hash(professional_text(e))))
        r = score_expert(db, project, e, emb if vector is not None else None, vector, w)
        out.append({"expert_id": str(eid), "name": r.name, "headline": r.headline, "eligibility": r.eligibility,
                    "fit": r.fit, "coverage": r.coverage, "features": r.features, "low_evidence": r.low_evidence,
                    "readiness": r.readiness, "readiness_blockers": r.readiness_blockers,
                    "reasons": [x.__dict__ for x in r.reasons], "years_experience": e.years_experience,
                    "skills": sorted(s.skill.name for s in e.skills),
                    "qualifications": qualifications(db, project, eid), "availability": availability(db, e, week, project)})
    return {"preset": name, "weights": w, "labels": LABELS, "experts": out}
