"""Assessment authoring: drafts, AI/template generation, reference files, pilot reviews, publication and audited
extra attempts. Published versions never change; a change is a new version."""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import DomainError, conflict, not_found
from app.integrations.storage import get_storage
from app.modules.assessments.files import check_upload, safe_filename
from app.modules.assessments.grading import QUIZ_TYPES
from app.modules.assessments.models import (AssessmentAttempt, AssessmentDefinition, AssessmentFile, AssessmentRequirement,
                                            AssessmentVersion, AttemptGrant, PilotReview)
from app.modules.assessments.schemas import AssessmentIn, GenerateIn, VersionIn
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile
from app.modules.notifications.service import notify


def kind_of(v: VersionIn) -> str:
    types = {q.type for q in v.questions}
    if types & {"file", "url"}:
        return "practical"
    quiz = {t in QUIZ_TYPES or t == "numeric" for t in types}
    return "quiz" if quiz == {True} else "written" if quiz == {False} else "mixed"


def _version_fields(body: VersionIn) -> dict:
    data = body.model_dump(mode="json")
    data["policy"] = body.policy.model_dump()
    if kind_of(body) == "practical" or any(q.type in ("short_text", "long_text") for q in body.questions):
        data["auto_decide"] = False if kind_of(body) == "practical" else data["auto_decide"]
    return data


def policy_decision(body_policy: dict, version_label: str, version_id: str = "new"):
    """Publication checkpoint of the shared compliance policy service: an assessment policy can add rules and
    declarations but never switch off a platform-mandatory safeguard."""
    from app.modules.compliance import policy as cp

    return cp.validate_level("assessment", f"assessment:{version_id}", version_label, (body_policy or {}).get("rules"),
                             (body_policy or {}).get("declarations"))


def _enforce_policy(body_policy: dict, version_label: str, version_id: str = "new") -> None:
    from app.modules.compliance import policy as cp

    cp.enforce(policy_decision(body_policy, version_label, version_id),
               message="This assessment can't be published until the policy findings are fixed")


def create(db: Session, body: AssessmentIn, user: User, generation: dict | None = None) -> AssessmentDefinition:
    draft = body.draft or generation is not None
    if not draft:
        _enforce_policy(body.version.policy.model_dump(), "1")
    d = AssessmentDefinition(name=body.name, description=body.description, kind=kind_of(body.version),
                             skill_tags=body.skill_tags, created_by=user.id)
    db.add(d)
    db.flush()
    v = AssessmentVersion(definition_id=d.id, version=1, status="draft" if draft else "published",
                          published_at=None if draft else clock.now(), published_by=None if draft else user.id,
                          generation=generation, **_version_fields(body.version))
    db.add(v)
    db.flush()
    audit.record(db, actor_id=user.id, entity_type="assessment", entity_id=d.id, action="assessment_created",
                 meta={"status": v.status, "generated": (generation or {}).get("source")})
    db.refresh(d)
    return d


def new_version(db: Session, d: AssessmentDefinition, body: VersionIn, user: User, draft: bool) -> AssessmentVersion:
    if any(v.status == "draft" for v in d.versions):
        raise conflict("draft_exists", "This assessment already has a draft; edit or publish it first")
    if not draft:
        _enforce_policy(body.policy.model_dump(), str((d.latest.version + 1) if d.latest else 1))
    v = AssessmentVersion(definition_id=d.id, version=(d.latest.version + 1) if d.latest else 1,
                          status="draft" if draft else "published", published_at=None if draft else clock.now(),
                          published_by=None if draft else user.id, **_version_fields(body))
    db.add(v)
    d.kind = kind_of(body)
    audit.record(db, actor_id=user.id, entity_type="assessment", entity_id=d.id, action="assessment_versioned",
                 meta={"version": v.version, "status": v.status})
    db.flush()
    return v


def generate(db: Session, body: GenerateIn, user: User) -> AssessmentDefinition:
    from app.modules.assessments.generation import brief_text, generate as gen

    name, description, version, provenance = gen(db, body)
    _, skills, _ = brief_text(db, body)
    return create(db, AssessmentIn(name=name, description=description, skill_tags=skills[:20], version=version, draft=True),
                  user, generation=provenance)


def _draft(db: Session, version_id: uuid.UUID, lock: bool = True) -> AssessmentVersion:
    from app.core.db import get_locked

    v = get_locked(db, AssessmentVersion, version_id) if lock else db.get(AssessmentVersion, version_id)
    if v is None:
        raise not_found("Assessment version")
    if v.status != "draft":
        raise conflict("version_published", "Published versions can't change. Create a new version instead.")
    return v


def update_draft(db: Session, version_id: uuid.UUID, body: VersionIn, user: User) -> AssessmentVersion:
    v = _draft(db, version_id)
    stored = dict(v.policy or {})
    for k, val in _version_fields(body).items():
        setattr(v, k, val)
    if body.policy is not None and v.policy is not None:
        # A client that doesn't send rules or declarations (the editor only edits the text fields) keeps the stored
        # ones; only an explicit value replaces them.
        sent = body.policy.model_fields_set
        v.policy = {**v.policy, **{k: stored[k] for k in ("rules", "declarations") if k not in sent and k in stored}}
    v.definition.kind = kind_of(body)
    audit.record(db, actor_id=user.id, entity_type="assessment", entity_id=v.definition_id, action="draft_edited",
                 meta={"version": v.version})
    return v


def publish(db: Session, version_id: uuid.UUID, user: User) -> AssessmentVersion:
    v = _draft(db, version_id)
    VersionIn.model_validate({**{k: getattr(v, k) for k in ("instructions", "deliverables", "policy", "questions",
                                                               "passing_score", "max_attempts", "validity_days",
                                                               "time_limit_minutes", "auto_decide")}})
    _enforce_policy(v.policy or {}, str(v.version), str(v.id))
    v.status, v.published_at, v.published_by = "published", clock.now(), user.id
    audit.record(db, actor_id=user.id, entity_type="assessment", entity_id=v.definition_id, action="assessment_published",
                 meta={"version": v.version, "pilot_reviews": len(pilot_reviews(db, v.id))})
    return v


def add_reference_file(db: Session, version_id: uuid.UUID, filename: str, data: bytes, user: User) -> AssessmentFile:
    v = _draft(db, version_id)
    content_type, digest = check_upload(filename, data)
    f = AssessmentFile(id=uuid.uuid4(), version_id=v.id, filename=safe_filename(filename), content_type=content_type,
                       sha256=digest, size_bytes=len(data), uploaded_by=user.id, storage_key="")
    f.storage_key = f"assessments/{v.id}/reference/{f.id}"
    get_storage().put(f.storage_key, data, content_type)
    db.add(f)
    audit.record(db, actor_id=user.id, entity_type="assessment", entity_id=v.definition_id, action="reference_file_added",
                 meta={"version": v.version, "file": f.filename})
    return f


def reference_files(db: Session, version_id: uuid.UUID) -> list[AssessmentFile]:
    return list(db.scalars(select(AssessmentFile).where(AssessmentFile.version_id == version_id).order_by(AssessmentFile.created_at)))


def can_read_reference(db: Session, version_id: uuid.UUID, expert_id: uuid.UUID) -> bool:
    """Candidates see reference files only for a version they have a step for (or an attempt on); pilot reviewers
    only for the version they were invited to review."""
    from app.modules.applications.models import Application
    from app.modules.projects.models import ProjectMembership

    if db.scalar(select(PilotReview.id).where(PilotReview.version_id == version_id, PilotReview.expert_id == expert_id)):
        return True
    if db.scalar(select(AssessmentAttempt.id).where(AssessmentAttempt.version_id == version_id, AssessmentAttempt.expert_id == expert_id)):
        return True
    via_app = select(AssessmentRequirement.id).join(Application, Application.id == AssessmentRequirement.application_id).where(
        AssessmentRequirement.version_id == version_id, Application.expert_id == expert_id)
    via_member = select(AssessmentRequirement.id).join(ProjectMembership, ProjectMembership.id == AssessmentRequirement.membership_id).where(
        AssessmentRequirement.version_id == version_id, ProjectMembership.expert_id == expert_id)
    return bool(db.scalar(via_app.limit(1)) or db.scalar(via_member.limit(1)))


# --- Pilot reviews ---------------------------------------------------------------------------------

def invite_pilot(db: Session, version_id: uuid.UUID, expert_id: uuid.UUID, user: User) -> PilotReview:
    v = _draft(db, version_id, lock=False)
    expert = db.get(ExpertProfile, expert_id)
    if expert is None:
        raise not_found("Expert")
    if expert.profile_confirmed_at is None:
        raise conflict("profile_incomplete", "Only experts with a confirmed profile can pilot an assessment")
    if db.scalar(select(AssessmentAttempt.id).where(AssessmentAttempt.version_id == v.id, AssessmentAttempt.expert_id == expert.id)):
        raise conflict("already_candidate", "This expert has attempted this version")
    if db.scalar(select(PilotReview.id).where(PilotReview.version_id == v.id, PilotReview.expert_id == expert.id)):
        raise conflict("already_invited", "This expert is already reviewing this draft")
    r = PilotReview(version_id=v.id, expert_id=expert.id, invited_by=user.id, status="invited")
    db.add(r)
    db.flush()
    audit.record(db, actor_id=user.id, entity_type="pilot_review", entity_id=r.id, expert_id=expert.id,
                 action="pilot_invited", meta={"version_id": str(v.id)})
    notify(db, expert.user_id, "pilot_review", f"Review a draft assessment: {v.definition.name}",
           "Your feedback helps us make the assessment fair and clear. You won't be able to take this version yourself.",
           f"/expert/pilot-reviews/{r.id}")
    return r


def pilot_reviews(db: Session, version_id: uuid.UUID) -> list[PilotReview]:
    return list(db.scalars(select(PilotReview).where(PilotReview.version_id == version_id).order_by(PilotReview.created_at)))


def my_pilot(db: Session, review_id: uuid.UUID, expert: ExpertProfile) -> PilotReview:
    r = db.get(PilotReview, review_id)
    if r is None or r.expert_id != expert.id:
        raise not_found("Pilot review")
    return r


def submit_pilot(db: Session, review_id: uuid.UUID, expert: ExpertProfile, clarity: int, difficulty: int, feedback: str, user: User) -> PilotReview:
    r = my_pilot(db, review_id, expert)
    if r.status == "submitted":
        raise conflict("already_submitted", "You've already sent feedback for this draft")
    if r.version.status != "draft":
        raise conflict("version_published", "This assessment has been published; feedback is closed")
    r.clarity_rating, r.difficulty_rating, r.feedback = clarity, difficulty, feedback.strip()
    r.status, r.submitted_at = "submitted", clock.now()
    audit.record(db, actor_id=user.id, entity_type="pilot_review", entity_id=r.id, expert_id=expert.id, action="pilot_submitted")
    from app.modules.notifications.service import notify_ops

    notify_ops(db, "pilot_feedback", f"Pilot feedback: {r.version.definition.name}", expert.full_name,
               f"/ops/assessments/{r.version.definition_id}", project_id=None, permission="library.manage")
    return r


# --- Extra attempts ---------------------------------------------------------------------------------

def grant_attempt(db: Session, expert_id: uuid.UUID, version_id: uuid.UUID, reason: str, user: User,
                  in_scope=None) -> AttemptGrant:
    """One more attempt on this version for this expert. Earlier attempts and their results are kept. Steps that
    failed for lack of attempts reopen, and an application closed only for that reason goes back to assessing.
    in_scope(project_id) limits which projects' applications and memberships are reopened (others are left as they
    are, for their own project's ops to decide)."""
    from app.core.db import get_locked
    from app.modules.applications.models import Application
    from app.modules.applications.service import _transition as app_transition
    from app.modules.projects.models import ProjectMembership

    expert = get_locked(db, ExpertProfile, expert_id)
    version = db.get(AssessmentVersion, version_id)
    if expert is None or version is None:
        raise not_found("Expert or assessment version")
    if not reason or len(reason.strip()) < 10:
        raise DomainError("reason_required", "Explain why an extra attempt is granted (10+ characters)", 422)
    g = AttemptGrant(expert_id=expert.id, version_id=version.id, extra=1, reason=reason.strip(), granted_by=user.id)
    db.add(g)
    db.flush()
    reopened = []
    reqs = db.scalars(select(AssessmentRequirement).where(AssessmentRequirement.version_id == version.id,
                                                          AssessmentRequirement.status == "failed")).all()
    for r in reqs:
        parent = db.get(Application, r.application_id) if r.application_id else db.get(ProjectMembership, r.membership_id)
        if parent.expert_id != expert.id:
            continue
        if in_scope is not None and not in_scope(parent.job.project_id if r.application_id else parent.project_id):
            continue
        if r.application_id:
            app = get_locked(db, Application, r.application_id)
            if app.status == "rejected" and app.decision_reason == "Assessment attempts exhausted":
                app_transition(db, app, "assessing", user.id, f"Extra attempt granted: {reason.strip()}")
                app.decision_reason = app.decided_at = None
            elif app.status not in ("assessing", "under_review", "submitted"):
                continue
        r.status = "pending"
        reopened.append(str(r.id))
    audit.record(db, actor_id=user.id, entity_type="assessment_grant", entity_id=g.id, expert_id=expert.id,
                 action="attempt_granted", reason=reason.strip(), meta={"version_id": str(version.id), "reopened": reopened})
    notify(db, expert.user_id, "attempt_granted", f"Another attempt: {version.definition.name}",
           "Ops granted you an extra attempt. Your earlier attempts are kept on record.", "/expert/applications")
    return g
