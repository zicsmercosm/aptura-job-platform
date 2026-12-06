"""Assessment engine: attempts, limits, grading and carry-over of valid passes."""
import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_locked

from app.core import clock
from app.core.errors import DomainError, conflict, forbidden, not_found
from app.core.state import ATTEMPT
from app.integrations.ai import get_llm
from app.integrations.ai.prompts import MAX_ANSWER_CHARS
from app.modules.assessments.grading import QUIZ_TYPES, WRITTEN_TYPES, rubric_score, score_quiz_question, total_percent
from app.modules.assessments.models import AssessmentAttempt, AssessmentRequirement, AssessmentVersion
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile
from app.modules.notifications.service import notify, notify_ops
from app.modules.outbox.service import enqueue

GRACE = timedelta(minutes=2)


def valid_pass(db: Session, expert_id: uuid.UUID, version_id: uuid.UUID) -> AssessmentAttempt | None:
    """A passed attempt on the same immutable version that has not expired. Changed versions never carry over."""
    return db.scalar(
        select(AssessmentAttempt)
        .where(
            AssessmentAttempt.expert_id == expert_id,
            AssessmentAttempt.version_id == version_id,
            AssessmentAttempt.status == "passed",
            AssessmentAttempt.valid_until > clock.now(),
        )
        .order_by(AssessmentAttempt.final_score.desc())
        .limit(1)
    )


def _still_valid(db: Session, req: AssessmentRequirement) -> bool:
    attempt = db.get(AssessmentAttempt, req.satisfying_attempt_id) if req.satisfying_attempt_id else None
    return bool(attempt and attempt.status == "passed" and attempt.valid_until and attempt.valid_until > clock.now())


UNRESOLVED = ("in_progress", "submitted", "grading", "auto_graded", "awaiting_review", "grading_failed")


def _out_of_attempts(db: Session, expert_id: uuid.UUID, version: AssessmentVersion) -> bool:
    """No attempt left to start and none still unresolved. An attempt in progress or being graded (e.g. a retake
    started through a sibling step) can still produce a pass, so until it resolves a step must not fail.
    One aggregate, so the attempt count and the unresolved check come from the same snapshot."""
    used, unresolved = db.execute(
        select(func.count(), func.count().filter(AssessmentAttempt.status.in_(UNRESOLVED))).where(
            AssessmentAttempt.expert_id == expert_id, AssessmentAttempt.version_id == version.id
        )
    ).one()
    return used >= version.max_attempts and not unresolved


def _reopen_expired(db: Session, req: AssessmentRequirement) -> None:
    """A step whose pass has expired goes back to pending (or to another still-valid pass), so it can be retaken."""
    from app.modules.applications.service import refresh_application
    from app.modules.projects.service import refresh_membership

    expert_id = _parent_expert(db, req)
    prior = valid_pass(db, expert_id, req.version_id)
    if prior:
        req.status = "satisfied"
    else:
        # With no attempts left the step can't be retaken, so it fails (the parent then closes the usual way) rather
        # than sitting pending, waiting for a retake that could never start.
        version = db.get(AssessmentVersion, req.version_id)
        req.status = "failed" if _out_of_attempts(db, expert_id, version) else "pending"
    req.satisfying_attempt_id = prior.id if prior else None
    req.carried_over = bool(prior)
    db.flush()
    if req.application_id:
        refresh_application(db, req.application_id)
    else:
        refresh_membership(db, req.membership_id)


def reopen_expired(db: Session, req: AssessmentRequirement) -> None:
    _reopen_expired(db, req)


def attempts_used(db: Session, expert_id: uuid.UUID, version_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count()).where(AssessmentAttempt.expert_id == expert_id, AssessmentAttempt.version_id == version_id)
    ) or 0


def build_requirements(db: Session, expert_id: uuid.UUID, version_ids: list[uuid.UUID], **parent) -> list[AssessmentRequirement]:
    reqs = []
    for pos, vid in enumerate(version_ids):
        prior = valid_pass(db, expert_id, vid)
        req = AssessmentRequirement(
            version_id=vid,
            position=pos,
            status="satisfied" if prior else "pending",
            satisfying_attempt_id=prior.id if prior else None,
            carried_over=bool(prior),
            **parent,
        )
        db.add(req)
        reqs.append(req)
    db.flush()
    return reqs


def _owned_requirement(db: Session, req_id: uuid.UUID, expert: ExpertProfile) -> AssessmentRequirement:
    from app.modules.applications.models import Application
    from app.modules.projects.models import ProjectMembership

    req = db.get(AssessmentRequirement, req_id)
    if req is None:
        raise not_found("Assessment step")
    owner = (
        db.get(Application, req.application_id).expert_id if req.application_id else db.get(ProjectMembership, req.membership_id).expert_id
    )
    if owner != expert.id:
        raise forbidden()
    return req


OPEN_APPLICATION = {"submitted", "assessing", "under_review"}
OPEN_MEMBERSHIP = {"invited", "requirements_pending", "ready"}


def _require_open_parent(db: Session, req: AssessmentRequirement, lock: bool = False) -> None:
    """Assessment work is only for applications and memberships still in progress (not withdrawn, ended or decided).

    With lock=True the parent row stays locked until the transaction ends, so a withdrawal or removal cannot commit
    between this check and the work it guards."""
    from app.modules.applications.models import Application
    from app.modules.projects.models import ProjectMembership

    model, ident, allowed = (
        (Application, req.application_id, OPEN_APPLICATION) if req.application_id else (ProjectMembership, req.membership_id, OPEN_MEMBERSHIP)
    )
    status = (get_locked(db, model, ident) if lock else db.get(model, ident)).status
    if status not in allowed:
        raise conflict("parent_closed", f"This step belongs to something that is now {status}; it can't be taken")


def _lock_open_parent(db: Session, expert_id: uuid.UUID, version_id: uuid.UUID) -> bool:
    """Lock every application and membership of this expert that needs this version, then say whether any is still
    in progress. The locks are held until the transaction ends, so none can close between this check and the work
    it guards."""
    from app.modules.applications.models import Application
    from app.modules.projects.models import ProjectMembership

    statuses = db.execute(
        select(Application.status).join(AssessmentRequirement, AssessmentRequirement.application_id == Application.id)
        .where(AssessmentRequirement.version_id == version_id, Application.expert_id == expert_id)
        .order_by(Application.id).with_for_update(of=Application)
    ).scalars().all()
    if any(st in OPEN_APPLICATION for st in statuses):
        return True
    statuses = db.execute(
        select(ProjectMembership.status).join(AssessmentRequirement, AssessmentRequirement.membership_id == ProjectMembership.id)
        .where(AssessmentRequirement.version_id == version_id, ProjectMembership.expert_id == expert_id)
        .order_by(ProjectMembership.id).with_for_update(of=ProjectMembership)
    ).scalars().all()
    return any(st in OPEN_MEMBERSHIP for st in statuses)


def start_attempt(db: Session, expert: ExpertProfile, req_id: uuid.UUID, actor: User) -> AssessmentAttempt:
    # Lock the expert row so two concurrent "start" clicks cannot both pass the attempt-limit check.
    # FOR NO KEY UPDATE: serialises start requests without blocking foreign-key checks (e.g. a pool membership
    # inserted while ops accepts an application), which would otherwise deadlock against the parent lock below.
    db.execute(select(ExpertProfile.id).where(ExpertProfile.id == expert.id).with_for_update(key_share=True))
    req = _owned_requirement(db, req_id, expert)
    _require_open_parent(db, req, lock=True)  # locked, so it can't close while the repair below is written
    if req.status == "satisfied" and not _still_valid(db, req):
        # Persist the repair (re-pointed at another valid pass, or reopened with its parent moved back) before any
        # refusal below (already_satisfied, awaiting_result, attempts_exhausted) rolls the request back.
        _reopen_expired(db, req)
        db.commit()
        db.execute(select(ExpertProfile.id).where(ExpertProfile.id == expert.id).with_for_update(key_share=True))  # re-take
        db.refresh(req)
    # Re-check under a parent row lock held until the attempt is created: a withdrawal or removal that committed since
    # the first check (or during the repair commit above) is seen, and none can commit before this request does.
    _require_open_parent(db, req, lock=True)
    if req.status == "satisfied":
        raise conflict("already_satisfied", "You have already passed this step")
    version = req.version
    open_attempt = db.scalar(
        select(AssessmentAttempt).where(
            AssessmentAttempt.expert_id == expert.id,
            AssessmentAttempt.version_id == version.id,
            AssessmentAttempt.status == "in_progress",
        )
    )
    if open_attempt:
        return open_attempt  # resume
    pending = db.scalar(
        select(AssessmentAttempt.id).where(
            AssessmentAttempt.expert_id == expert.id,
            AssessmentAttempt.version_id == version.id,
            AssessmentAttempt.status.in_(["submitted", "grading", "auto_graded", "awaiting_review", "grading_failed"]),
        )
    )
    if pending:
        raise conflict("awaiting_result", "Your previous attempt is still being reviewed")
    used = attempts_used(db, expert.id, version.id)
    if used >= version.max_attempts:
        raise conflict("attempts_exhausted", f"You have used all {version.max_attempts} attempts for this assessment")
    now = clock.now()
    attempt = AssessmentAttempt(
        expert_id=expert.id,
        version_id=version.id,
        attempt_no=used + 1,
        status="in_progress",
        started_at=now,
        deadline_at=now + timedelta(minutes=version.time_limit_minutes) if version.time_limit_minutes else None,
    )
    db.add(attempt)
    db.flush()
    audit.record(
        db, actor_id=actor.id, entity_type="attempt", entity_id=attempt.id, expert_id=expert.id,
        action="attempt_started", to_state="in_progress", meta={"attempt_no": attempt.attempt_no},
    )
    return attempt


def submit_attempt(db: Session, expert: ExpertProfile, attempt_id: uuid.UUID, answers: dict, actor: User) -> AssessmentAttempt:
    attempt = get_locked(db, AssessmentAttempt, attempt_id)
    if attempt is None or attempt.expert_id != expert.id:
        raise not_found("Attempt")
    ATTEMPT.assert_can(attempt.status, "submitted")
    if not _lock_open_parent(db, expert.id, attempt.version_id):
        # Everything this attempt was for has since been withdrawn, removed or decided: don't grade (or bill) it.
        raise conflict("parent_closed", "The application or project this test was for is no longer in progress")
    now = clock.now()
    late = bool(attempt.deadline_at and now > attempt.deadline_at + GRACE)
    questions = attempt.version.questions
    known = {q["id"] for q in questions}
    too_long = [q["id"] for q in questions if q["type"] in WRITTEN_TYPES and len(str(answers.get(q["id"]) or "")) > MAX_ANSWER_CHARS]
    if too_long:
        # Graders only ever see an answer in full, so an answer longer than they accept is refused here rather
        # than silently cut.
        raise DomainError("answer_too_long", f"Answers are limited to {MAX_ANSWER_CHARS:,} characters ({', '.join(too_long)})", 422)
    attempt.answers = {k: v for k, v in answers.items() if k in known}
    attempt.submitted_at = now
    attempt.status = "submitted"

    breakdown = []
    has_written = False
    for q in questions:
        if q["type"] in QUIZ_TYPES:
            breakdown.append(score_quiz_question(q, attempt.answers.get(q["id"])))
        else:
            has_written = True
            breakdown.append({"question_id": q["id"], "type": q["type"], "points": q.get("points", 1), "earned": None})
    attempt.breakdown = breakdown
    meta = {"late": late}
    if has_written:
        ATTEMPT.assert_can("submitted", "grading")
        attempt.status = "grading"
        enqueue(db, "attempt.submitted", {"attempt_id": str(attempt.id)}, f"grade:{attempt.id}:1")
    else:
        attempt.auto_score = total_percent(breakdown)
        attempt.grading_source = "deterministic"
        attempt.status = "auto_graded"
    audit.record(db, actor_id=actor.id, entity_type="attempt", entity_id=attempt.id, expert_id=expert.id,
                 action="attempt_submitted", to_state=attempt.status, meta=meta)
    db.flush()
    if attempt.status == "auto_graded" and attempt.version.auto_decide:
        passed = attempt.auto_score >= attempt.version.passing_score
        _decide(db, attempt, "passed" if passed else "failed", attempt.auto_score, None, None)
    elif attempt.status == "auto_graded":
        notify_ops(db, "attempt_review", "Assessment ready for review", attempt.version.definition.name, "/ops/reviews")
    return attempt


def grade_attempt(db: Session, attempt_id: str) -> None:
    """Worker handler for 'attempt.submitted': rubric-grade written answers via the AI provider."""
    attempt = get_locked(db, AssessmentAttempt, attempt_id)
    if attempt is None or attempt.status not in ("grading", "grading_failed"):
        return
    ai = get_llm()
    questions = {q["id"]: q for q in attempt.version.questions}
    breakdown = []
    needs_human = False
    model_id = None
    for item in attempt.breakdown:
        q = questions[item["question_id"]]
        if q["type"] not in WRITTEN_TYPES:
            breakdown.append(item)
            continue
        answer = str(attempt.answers.get(q["id"]) or "").strip()
        if not answer:
            breakdown.append({**item, "earned": 0, "criteria": [], "feedback": "No answer given."})
            continue
        if len(answer) > MAX_ANSWER_CHARS:  # stored before the submit limit existed: a person grades it in full
            needs_human = True
            breakdown.append({**item, "earned": None, "criteria": [], "feedback": None})
            continue
        result = ai.grade_answer(q["prompt"], q.get("rubric", []), answer)
        if result is None:
            needs_human = True
            breakdown.append({**item, "earned": None, "criteria": [], "feedback": None})
            continue
        model_id = result.model_id
        criteria = [c.model_dump() for c in result.output.criteria]
        pct = rubric_score(q.get("rubric", []), criteria)
        breakdown.append({**item, "earned": round(item["points"] * pct / 100, 2), "percent": pct,
                          "criteria": criteria, "feedback": result.output.feedback, "usage": result.usage})
    attempt.breakdown = breakdown
    attempt.grading_model = model_id
    if needs_human:
        attempt.status = "awaiting_review"
        attempt.grading_source = "manual"
        title = "Written answers need manual grading"
    else:
        attempt.status = "auto_graded"
        attempt.grading_source = "ai"
        attempt.auto_score = total_percent(breakdown)
        title = "AI-graded assessment ready for review"
    audit.record(db, actor_id=None, entity_type="attempt", entity_id=attempt.id, expert_id=attempt.expert_id,
                 action="attempt_graded", to_state=attempt.status, meta={"auto_score": attempt.auto_score})
    notify_ops(db, "attempt_review", title, attempt.version.definition.name, "/ops/reviews")


def review_attempt(db: Session, attempt_id: uuid.UUID, outcome: str, final_score: int | None, reason: str | None, actor: User) -> AssessmentAttempt:
    attempt = get_locked(db, AssessmentAttempt, attempt_id)
    if attempt is None:
        raise not_found("Attempt")
    if outcome not in ("passed", "failed"):
        raise DomainError("invalid_outcome", "Outcome must be passed or failed", 422)
    ATTEMPT.assert_can(attempt.status, outcome)
    score = final_score if final_score is not None else attempt.auto_score
    if score is None:
        raise DomainError("score_required", "Enter a score: this attempt has no automatic score", 422)
    recommended = None if attempt.auto_score is None else ("passed" if attempt.auto_score >= attempt.version.passing_score else "failed")
    is_override = attempt.status in ("passed", "failed") or (recommended is not None and recommended != outcome) or (
        final_score is not None and attempt.auto_score is not None and final_score != attempt.auto_score
    )
    if is_override and not (reason and reason.strip()):
        raise DomainError("reason_required", "Give a reason when overriding the automatic result", 422)
    _decide(db, attempt, outcome, score, actor, reason)
    return attempt


def _decide(db: Session, attempt: AssessmentAttempt, outcome: str, score: int, actor: User | None, reason: str | None) -> None:
    previous = attempt.status
    attempt.status = outcome
    attempt.final_score = score
    attempt.decided_by = actor.id if actor else None
    attempt.decision_reason = reason
    attempt.decided_at = clock.now()
    attempt.valid_until = clock.now() + timedelta(days=attempt.version.validity_days) if outcome == "passed" else None
    audit.record(db, actor_id=actor.id if actor else None, entity_type="attempt", entity_id=attempt.id,
                 expert_id=attempt.expert_id, action="attempt_decided", from_state=previous, to_state=outcome,
                 reason=reason, meta={"score": score})
    expert = db.get(ExpertProfile, attempt.expert_id)
    name = attempt.version.definition.name
    notify(db, expert.user_id, "attempt_result",
           f"{'Passed' if outcome == 'passed' else 'Not passed'}: {name}",
           f"Score {score}%." + ("" if outcome == "passed" else " Check your applications for next steps."),
           "/expert/applications")
    db.flush()
    _propagate(db, attempt)


def _propagate(db: Session, attempt: AssessmentAttempt) -> None:
    """Update every open requirement this result affects, then let parents recompute their state."""
    from app.modules.applications.service import refresh_application
    from app.modules.projects.service import refresh_membership

    reqs = db.scalars(
        select(AssessmentRequirement).where(AssessmentRequirement.version_id == attempt.version_id)
    ).all()
    reqs = [r for r in reqs if _parent_expert(db, r) == attempt.expert_id]
    # Parents first, then requirements (as start/accept do before the expiry repair writes a requirement), and all
    # parents in one fixed order (applications, then memberships, each by id), as submission locks them, so none of
    # these paths can deadlock on another.
    _lock_parents(db, reqs)
    # Read after the parent locks (READ COMMITTED): a retake resolved by a concurrent request is seen.
    exhausted = _out_of_attempts(db, attempt.expert_id, attempt.version)
    for req in reqs:
        db.refresh(req)
        if attempt.status == "passed" and (
            req.status != "satisfied" or (not _still_valid(db, req) and _parent_open(db, req))
        ):
            # Unsatisfied steps are always brought up to date (also on closed parents, so a reopen sees the pass).
            # A satisfied step whose linked pass expired is re-pointed only while its parent is open (e.g. a sibling
            # requirement on the same version, retaken through another one); closed history is left as it was.
            req.status, req.satisfying_attempt_id = "satisfied", attempt.id
        elif attempt.status == "failed":
            if req.satisfying_attempt_id == attempt.id:  # override of a previous pass
                req.status, req.satisfying_attempt_id = "pending", None
            if req.status == "pending" and exhausted:
                req.status = "failed"
        else:
            continue
        db.flush()
        if req.application_id:
            refresh_application(db, req.application_id)
        else:
            refresh_membership(db, req.membership_id)


def _lock_parents(db: Session, reqs: list[AssessmentRequirement]) -> None:
    from app.modules.applications.models import Application
    from app.modules.projects.models import ProjectMembership

    for model, ids in ((Application, {r.application_id for r in reqs if r.application_id}),
                       (ProjectMembership, {r.membership_id for r in reqs if r.membership_id})):
        if ids:
            db.execute(select(model.id).where(model.id.in_(ids)).order_by(model.id).with_for_update())


def _parent_open(db: Session, req: AssessmentRequirement) -> bool:
    from app.modules.applications.models import Application
    from app.modules.projects.models import ProjectMembership

    if req.application_id:
        return db.scalar(select(Application.status).where(Application.id == req.application_id)) in OPEN_APPLICATION
    return db.scalar(select(ProjectMembership.status).where(ProjectMembership.id == req.membership_id)) in OPEN_MEMBERSHIP


def _parent_expert(db: Session, req: AssessmentRequirement) -> uuid.UUID:
    from app.modules.applications.models import Application
    from app.modules.projects.models import ProjectMembership

    if req.application_id:
        return db.scalar(select(Application.expert_id).where(Application.id == req.application_id))
    return db.scalar(select(ProjectMembership.expert_id).where(ProjectMembership.id == req.membership_id))


def get_version(db: Session, version_id: uuid.UUID) -> AssessmentVersion:
    v = db.get(AssessmentVersion, version_id)
    if v is None:
        raise not_found("Assessment version")
    return v
