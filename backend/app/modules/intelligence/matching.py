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
from app.modules.intelligence.eligibility import evaluate
from app.modules.onboarding.service import readiness
from app.modules.projects.models import Project, ProjectMembership

POLICY_VERSION = "match-v2"
WEIGHTS = {"skills": 35, "domain": 25, "assessments": 20, "experience": 15, "past_performance": 5}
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
                 project_vector: list[float] | None = None) -> MatchResult:
    reasons: list[Reason] = []
    features: dict[str, float | None] = dict.fromkeys(WEIGHTS)
    skill_names = {_norm(s.skill.name): s for s in expert.skills}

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

    known = {k: v for k, v in features.items() if v is not None}
    known_weight = sum(WEIGHTS[k] for k in known)
    fit = round(sum(WEIGHTS[k] * v for k, v in known.items()) / known_weight, 1) if known_weight else None
    coverage = round(known_weight / sum(WEIGHTS.values()), 2)
    unknown = [LABELS[k] for k, v in features.items() if v is None]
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


def rank(db: Session, project: Project, min_coverage: float = 0.0, limit: int = 50) -> list[MatchResult]:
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
    results = [score_expert(db, project, e, emb.get(e.id), project_vector) for e in experts]
    results = [r for r in results if r.coverage >= min_coverage]
    order = {"eligible": 2, "unknown": 1, "ineligible": 0}
    results.sort(key=lambda r: (order[r.eligibility], r.fit or 0, r.coverage), reverse=True)
    return results[:limit]
