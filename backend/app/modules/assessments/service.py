"""Assessment engine: attempts, limits, grading and carry-over of valid passes."""
import math
import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_locked

from app.core import clock
from app.core.errors import DomainError, conflict, forbidden, not_found
from app.core.state import ATTEMPT
from app.integrations.ai import get_llm
from app.integrations.ai.prompts import GRADE_PROMPT_VERSION, MAX_ANSWER_CHARS
from app.modules.assessments.grading import (MANUAL_TYPES, NUMERIC_TYPES, QUIZ_TYPES, WRITTEN_TYPES, rubric_score,
                                             score_numeric_question, score_quiz_question, total_percent)
from app.modules.assessments.models import (AssessmentAttempt, AssessmentRequirement, AssessmentVersion, AttemptFile,
                                            AttemptGrant, PilotReview)
from app.modules.ai_usage import service as ai_usage
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile
from app.modules.access.resolve import projects_of_attempt, projects_of_session
from app.modules.notifications.service import notify, notify_ops, notify_ops_projects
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


def attempts_allowed(db: Session, expert_id: uuid.UUID, version: AssessmentVersion) -> int:
    """The version's attempt limit plus any audited extra attempts granted to this expert."""
    extra = db.scalar(select(func.coalesce(func.sum(AttemptGrant.extra), 0)).where(
        AttemptGrant.expert_id == expert_id, AttemptGrant.version_id == version.id)) or 0
    return version.max_attempts + int(extra)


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
    return used >= attempts_allowed(db, expert_id, version) and not unresolved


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
    if version_ids:  # the decision lock (resolve.lock_decision_subject): a review can't miss a requirement added now
        db.execute(select(ExpertProfile.id).where(ExpertProfile.id == expert_id).with_for_update(key_share=True))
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


def start_attempt(db: Session, expert: ExpertProfile, req_id: uuid.UUID, actor: User, acknowledge_policy: bool = False) -> AssessmentAttempt:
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
    if version.status != "published":
        raise conflict("version_not_published", "This assessment is not published yet")
    if db.scalar(select(PilotReview.id).where(PilotReview.expert_id == expert.id, PilotReview.version_id == version.id)):
        # A pilot reviewer has seen the answer keys and rubric guidance for this exact version.
        raise conflict("pilot_reviewer", "You reviewed this assessment before it was published, so you can't take this "
                       "version. Contact support: ops can assign a different assessment.")
    from app.modules.compliance.service import require_policy_acknowledgement

    require_policy_acknowledgement(db, actor, version, acknowledge_policy)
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
    allowed = attempts_allowed(db, expert.id, version)
    if used >= allowed:
        raise conflict("attempts_exhausted", f"You have used all {allowed} attempts for this assessment")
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


def attempt_project_ids(db: Session, attempt: AssessmentAttempt) -> list[uuid.UUID]:
    """Every project whose policy also applies: those that use this version as a project test for this expert. All of
    live ones count (an unanswered invitation too), so a looser project can never weaken a stricter one."""
    from app.modules.projects.models import ProjectMembership

    return list(db.scalars(select(ProjectMembership.project_id).join(
        AssessmentRequirement, AssessmentRequirement.membership_id == ProjectMembership.id).where(
        AssessmentRequirement.version_id == attempt.version_id, ProjectMembership.expert_id == attempt.expert_id,
        ProjectMembership.status.in_(("invited", "requirements_pending", "ready", "assigned")))
        .order_by(ProjectMembership.created_at)).unique())


def required_declarations(db: Session, attempt: AssessmentAttempt):
    from app.modules.compliance import policy as cp

    return cp.assessment_declarations(db, attempt.version, attempt_project_ids(db, attempt))


def _draft_answers(questions: list[dict], answers: dict) -> dict:
    by_id = {q["id"]: q for q in questions}
    out = {}
    for k, v in answers.items():
        if k not in by_id:
            continue
        if isinstance(v, str):
            v = v[:MAX_ANSWER_CHARS + 1000]
        elif isinstance(v, list):
            # Lossless for every real selection (bounded by the question's own options), so a saved draft never
            # drops a choice the expert made; anything else is discarded rather than truncated.
            allowed = {str(o.get("id")) for o in by_id[k].get("options") or []}
            v = [x for x in dict.fromkeys(str(x) for x in v[:500]) if x in allowed]
        elif isinstance(v, float) and not math.isfinite(v):
            v = None
        out[k] = v
    return out


def save_draft(db: Session, expert: ExpertProfile, attempt_id: uuid.UUID, answers: dict) -> AssessmentAttempt:
    """Server-side draft of an in-progress attempt (also past its deadline: a late attempt is still submittable)."""
    attempt = get_locked(db, AssessmentAttempt, attempt_id)
    if attempt is None or attempt.expert_id != expert.id:
        raise not_found("Attempt")
    if attempt.status != "in_progress":
        raise conflict("not_in_progress", "This attempt has already been submitted")
    attempt.answers = {**(attempt.answers or {}), **_draft_answers(attempt.version.questions, answers)}
    attempt.draft_saved_at = clock.now()
    return attempt


def submit_attempt(db: Session, expert: ExpertProfile, attempt_id: uuid.UUID, answers: dict, actor: User,
                   declarations: list[str] | None = None) -> AssessmentAttempt:
    from app.modules.compliance import policy as cp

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
    # Submission checkpoint of the shared compliance policy service: required declarations at this version, and no
    # banking or identity numbers in written answers. When blocked, the answers are kept as the server-side draft.
    required = required_declarations(db, attempt)
    texts = {f"answers.{q['id']}": str(answers.get(q["id"]) or "") for q in questions
             if q["type"] in WRITTEN_TYPES and isinstance(answers.get(q["id"]), str)}
    decision = cp.submission_check(required, declarations, texts)
    if decision.outcome == "blocked":
        attempt.answers = {**(attempt.answers or {}), **_draft_answers(questions, answers)}
        attempt.draft_saved_at = now
        db.commit()
        raise cp.policy_error(decision, "Your answers are saved. Fix the highlighted items, then submit again.")
    too_long = [q["id"] for q in questions if q["type"] in WRITTEN_TYPES and len(str(answers.get(q["id"]) or "")) > MAX_ANSWER_CHARS]
    if too_long:
        # Graders only ever see an answer in full, so an answer longer than they accept is refused here rather
        # than silently cut.
        raise DomainError("answer_too_long", f"Answers are limited to {MAX_ANSWER_CHARS:,} characters ({', '.join(too_long)})", 422)
    attempt.answers = _validated_answers(db, attempt, questions, {k: v for k, v in answers.items() if k in known})
    attempt.submitted_at = now
    attempt.status = "submitted"

    breakdown = []
    has_written = has_manual = False
    for q in questions:
        if q["type"] in QUIZ_TYPES:
            breakdown.append(score_quiz_question(q, attempt.answers.get(q["id"])))
        elif q["type"] in NUMERIC_TYPES:
            breakdown.append(score_numeric_question(q, attempt.answers.get(q["id"])))
        else:
            has_written |= q["type"] in WRITTEN_TYPES
            has_manual |= q["type"] in MANUAL_TYPES
            breakdown.append({"question_id": q["id"], "type": q["type"], "points": q.get("points", 1), "earned": None,
                              **({"manual": True} if q["type"] in MANUAL_TYPES else {})})
    attempt.breakdown = breakdown
    meta = {"late": late}
    if has_written:
        ATTEMPT.assert_can("submitted", "grading")
        attempt.status = "grading"
        enqueue(db, "attempt.submitted", {"attempt_id": str(attempt.id)}, f"grade:{attempt.id}:1")
    elif has_manual:
        # Practical work (files, links) is always reviewed by a person; nothing here is graded automatically.
        ATTEMPT.assert_can("submitted", "awaiting_review")
        attempt.status = "awaiting_review"
        attempt.grading_source = "manual"
        notify_ops_projects(db, "attempt_review", "Practical submission ready for review", attempt.version.definition.name,
                            "/ops/reviews", projects_of_attempt(db, attempt))
    else:
        attempt.auto_score = total_percent(breakdown)
        attempt.grading_source = "deterministic"
        attempt.status = "auto_graded"
    cp.record_declarations(db, actor.id, "attempt", attempt.id, required)
    meta["declarations"] = [d.key for d in required]
    audit.record(db, actor_id=actor.id, entity_type="attempt", entity_id=attempt.id, expert_id=expert.id,
                 action="attempt_submitted", to_state=attempt.status, meta=meta)
    db.flush()
    from app.modules.integrity import service as integrity

    integrity.check_attempt(db, attempt)  # review signals only: nothing below reads them
    if attempt.status == "auto_graded" and attempt.version.auto_decide:
        passed = attempt.auto_score >= attempt.version.passing_score
        _decide(db, attempt, "passed" if passed else "failed", attempt.auto_score, None, None)
    elif attempt.status == "auto_graded":
        notify_ops_projects(db, "attempt_review", "Assessment ready for review", attempt.version.definition.name, "/ops/reviews",
                            projects_of_attempt(db, attempt))
    return attempt


MAX_URL_CHARS = 2000


def _validated_answers(db: Session, attempt: AssessmentAttempt, questions: list[dict], answers: dict) -> dict:
    """Required answers present, numbers numeric, links http(s), files uploaded to this attempt for this question.
    A file question left blank uses the latest file the candidate uploaded for it."""
    from urllib.parse import urlparse

    problems: list[str] = []
    out = dict(answers)
    for q in questions:
        qid, a = q["id"], out.get(q["id"])
        if q["type"] == "file" and (a is None or a == ""):
            latest = db.scalar(select(AttemptFile.id).where(AttemptFile.attempt_id == attempt.id, AttemptFile.question_id == qid)
                               .order_by(AttemptFile.created_at.desc()).limit(1))
            if latest:
                out[qid] = a = str(latest)
        empty = a is None or (isinstance(a, str) and not a.strip()) or (isinstance(a, list) and not a)
        if empty:
            if q.get("required"):
                problems.append(f"{qid} is required")
            continue
        if q["type"] == "numeric":
            try:
                val = float(a)
            except (TypeError, ValueError):
                val = None
            if val is None or not math.isfinite(val):
                problems.append(f"{qid} must be a number")
            else:
                out[qid] = val
        elif q["type"] == "url":
            try:
                u = urlparse(str(a).strip()) if isinstance(a, str) else None
                _ = u.port if u else None  # raises on a malformed port
            except ValueError:
                u = None
            if not (u and u.scheme in ("http", "https") and u.netloc and len(str(a)) <= MAX_URL_CHARS):
                problems.append(f"{qid} must be an http(s) link")
            else:
                out[qid] = str(a).strip()
        elif q["type"] == "file":
            try:
                fid = uuid.UUID(str(a))
            except ValueError:
                fid = None
            f = db.get(AttemptFile, fid) if fid else None
            if f is None or f.attempt_id != attempt.id or f.question_id != qid:
                problems.append(f"{qid}: upload the file for this question first")
        elif q["type"] in QUIZ_TYPES:
            ids = {o["id"] for o in q.get("options", [])}
            picked = a if isinstance(a, list) else [a]
            if not all(isinstance(p, str) and p in ids for p in picked):
                problems.append(f"{qid}: choose from the listed options")
        elif not isinstance(a, str):
            problems.append(f"{qid} must be text")
    if problems:
        raise DomainError("invalid_answers", "Check your answers: " + "; ".join(problems), 422)
    return out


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
        if result.source == "ai":
            ai_usage.record(db, "grading", GRADE_PROMPT_VERSION, result.model_id, result.usage, subject_type="attempt", subject_id=attempt.id)
        criteria = [c.model_dump() for c in result.output.criteria]
        pct = rubric_score(q.get("rubric", []), criteria)
        if pct is None:  # the model did not score every rubric criterion: a person grades this answer
            needs_human = True
            breakdown.append({**item, "earned": None, "criteria": criteria, "feedback": None, "usage": result.usage,
                              "note": "AI suggestion incomplete: not every rubric criterion was scored"})
            continue
        breakdown.append({**item, "earned": round(item["points"] * pct / 100, 2), "percent": pct,
                          "criteria": criteria, "feedback": result.output.feedback, "usage": result.usage})
    attempt.breakdown = breakdown
    attempt.grading_model = model_id
    if any(b.get("manual") for b in breakdown):
        # Text answers may be AI-graded, but practical work waits for a person, so the whole attempt does too.
        attempt.status = "awaiting_review"
        attempt.grading_source = "ai_assisted" if model_id else "manual"
        title = "Practical submission ready for review"
    elif needs_human:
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
    notify_ops_projects(db, "attempt_review", title, attempt.version.definition.name, "/ops/reviews",
                        projects_of_attempt(db, attempt))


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


MAX_FILES_PER_QUESTION = 3


def upload_deliverable(db: Session, expert: ExpertProfile, attempt_id: uuid.UUID, question_id: str, filename: str, data: bytes) -> AttemptFile:
    """Store a candidate deliverable for a file question on the candidate's own in-progress attempt."""
    from app.integrations.storage import get_storage
    from app.modules.assessments.files import check_upload, safe_filename

    attempt = get_locked(db, AssessmentAttempt, attempt_id)
    if attempt is None or attempt.expert_id != expert.id:
        raise not_found("Attempt")
    if attempt.status != "in_progress":
        raise conflict("attempt_closed", "Files can only be added while the attempt is in progress")
    q = next((q for q in attempt.version.questions if q["id"] == question_id), None)
    if q is None or q["type"] != "file":
        raise DomainError("not_a_file_question", "This question doesn't take a file", 422)
    count = db.scalar(select(func.count()).where(AttemptFile.attempt_id == attempt.id, AttemptFile.question_id == question_id)) or 0
    if count >= MAX_FILES_PER_QUESTION:
        raise conflict("too_many_files", f"Up to {MAX_FILES_PER_QUESTION} uploads per question; the latest one is submitted")
    content_type, digest = check_upload(filename, data, q.get("allowed_types") or None)
    f = AttemptFile(id=uuid.uuid4(), attempt_id=attempt.id, question_id=question_id, filename=safe_filename(filename),
                    content_type=content_type, sha256=digest, size_bytes=len(data), storage_key="")
    f.storage_key = f"attempts/{attempt.id}/{f.id}"
    get_storage().put(f.storage_key, data, content_type)
    db.add(f)
    db.flush()
    audit.record(db, actor_id=expert.user_id, entity_type="attempt", entity_id=attempt.id, expert_id=expert.id,
                 action="deliverable_uploaded", meta={"question_id": question_id, "size": len(data)})
    return f
