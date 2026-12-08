"""Project compliance workspace: four tiers, one source of rules.

1. Platform safeguards (policy.PLATFORM_POLICIES): mandatory and locked; nothing here can switch them off.
2. Approved templates (PolicyTemplate, status approved, no project): reusable options a compliance owner manages.
3. Project configuration: a draft built from approved templates, published as a new ProjectPolicy version.
4. Custom requests (PolicyRequest): wording no template covers. Nothing in a request applies until a compliance owner
   approves it; approval turns it into a template usable by that project only.

Every rule set is validated by policy.validate_level, so a template, draft or request can only make policy stricter.
Publishing is a new version: earlier versions and every declaration made against them stay as they were, so completed
work is never invalidated; only new declarations use the new wording."""
from __future__ import annotations

import hashlib
import json
import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import DomainError, conflict, not_found
from app.core.db import get_locked
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.compliance import policy as cp
from app.modules.compliance.models import PolicyRequest, PolicyTemplate, ProjectPolicy, ProjectPolicyDraft, SubmissionDeclaration
from app.modules.notifications.service import notify_ops

WORKFLOW_LABELS = {"proposals": "Proposals", "assessments": "Assessments", "interviews": "Interviews",
                   "onboarding": "Joining the project (onboarding)", "staffing": "Staffing offers"}

# Approved starting templates (inserted once, idempotently). Plain-language explanations are shown in the builder.
DEFAULT_TEMPLATES: tuple[dict, ...] = (
    {"key": "no_ai_written_briefs", "title": "No AI-written briefs",
     "summary": "Proposals and written assessment answers must be written by the expert without AI writing tools.",
     "explanation": "Use this when the client is paying for the expert's own writing or judgement. Experts confirm they "
                    "didn't use an AI tool to write or rewrite their text, and the support assistant won't draft it.",
     "rules": {"ai_written_briefs_prohibited": True}, "declarations": [],
     "applies_to": ["proposals", "assessments"], "recommended_for": []},
    {"key": "strict_assistant", "title": "Strict assistant during independent work",
     "summary": "During assessments, interviews and proposal drafting the assistant gives no generated examples and uses no AI model.",
     "explanation": "Use this for high-stakes evaluation work. The assistant still answers procedure questions from "
                    "approved text and can hand over to a person.",
     "rules": {"assistant_examples_prohibited": True, "assistant_model_prohibited": True}, "declarations": [],
     "applies_to": ["assessments", "proposals", "interviews"], "recommended_for": []},
    {"key": "client_confidentiality", "title": "Client confidentiality acknowledgement",
     "summary": "Experts confirm they won't disclose the client's identity, data or task content.",
     "explanation": "Use this when the client must not be named outside the project, for example on CVs or social media.",
     "rules": {}, "declarations": [{"id": "client_confidentiality", "text": "I will not disclose the client's name, data or "
                                    "task content outside this project, including on my CV or social media."}],
     "applies_to": ["onboarding", "staffing"], "recommended_for": []},
    {"key": "personal_data_handling", "title": "Personal data handling",
     "summary": "Experts confirm they won't put personal data about real people into project tools unless a task needs it.",
     "explanation": "Use this when tasks involve realistic records or user data.",
     "rules": {}, "declarations": [{"id": "personal_data_handling", "text": "I will not enter personal data about real "
                                    "people into project tools unless the task explicitly requires it."}],
     "applies_to": ["onboarding", "proposals", "assessments"], "recommended_for": ["Data privacy", "Healthcare"]},
    {"key": "clinical_judgement", "title": "Clinical judgement statement",
     "summary": "Clinical answers reflect the expert's own judgement and are not advice to a real patient.",
     "explanation": "Recommended for medical and clinical projects.",
     "rules": {}, "declarations": [{"id": "clinical_judgement", "text": "My answers reflect my own clinical judgement and "
                                    "are not medical advice for a real patient."}],
     "applies_to": ["assessments", "proposals", "interviews"],
     "recommended_for": ["Clinical medicine", "Medicine", "Healthcare", "Physicians"]},
)


def _workflows(items: list[str] | None) -> list[str]:
    items = list(dict.fromkeys(items or []))
    bad = [w for w in items if w not in cp.WORKFLOWS]
    if bad or not items:
        raise DomainError("invalid_workflows", f"Say which workflows this applies to: {', '.join(cp.WORKFLOWS)}", 422)
    return items


def _validate(policy_id: str, rules: dict, declarations: list[dict]) -> cp.Decision:
    return cp.validate_level("project", policy_id, "draft", rules, declarations)


def ensure_defaults(db: Session) -> None:
    """Insert the starting templates once. Concurrent first callers (the workspace and review queue load in parallel)
    race on (key, version): ON CONFLICT DO NOTHING makes the loser a no-op instead of an IntegrityError."""
    have = set(db.scalars(select(PolicyTemplate.key).where(PolicyTemplate.project_id.is_(None))))
    missing = [t for t in DEFAULT_TEMPLATES if t["key"] not in have]
    if not missing:
        return
    now = clock.now()
    db.execute(insert(PolicyTemplate).values([{**t, "id": uuid.uuid4(), "version": 1, "status": "approved", "approved_at": now}
                                              for t in missing]).on_conflict_do_nothing(index_elements=["key", "version"]))
    db.flush()


def template_out(t: PolicyTemplate, recommended: bool = False) -> dict:
    return {"id": str(t.id), "key": t.key, "version": t.version, "title": t.title, "summary": t.summary,
            "explanation": t.explanation, "rules": t.rules, "rule_labels": {k: cp.RULE_LABELS.get(k, k) for k in t.rules},
            "declarations": t.declarations, "applies_to": list(t.applies_to or []),
            "recommended_for": list(t.recommended_for or []), "status": t.status,
            "project_id": str(t.project_id) if t.project_id else None, "recommended": recommended,
            "approved_at": t.approved_at.isoformat() if t.approved_at else None}


# --- Tier 2: templates (compliance owners) -------------------------------------------------------------------------

def save_template(db: Session, actor: User, *, key: str, title: str, summary: str, explanation: str, rules: dict,
                  declarations: list[dict], applies_to: list[str], recommended_for: list[str]) -> PolicyTemplate:
    """A new template version (draft). Approved versions are never edited in place."""
    cp.enforce(_validate(f"template:{key}", rules, declarations), message="This template can't be saved until the findings are fixed")
    latest = db.scalar(select(func.max(PolicyTemplate.version)).where(PolicyTemplate.key == key))
    t = PolicyTemplate(key=key, version=(latest or 0) + 1, title=title.strip(), summary=summary.strip(),
                       explanation=explanation.strip(), rules=rules, declarations=declarations,
                       applies_to=_workflows(applies_to), recommended_for=recommended_for, status="draft",
                       created_by=actor.id)
    db.add(t)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="policy_template", entity_id=t.id, action="policy_template_drafted",
                 meta={"key": key, "version": t.version}, project_id=None)
    return t


def set_template_status(db: Session, template_id: uuid.UUID, status: str, actor: User) -> PolicyTemplate:
    t = get_locked(db, PolicyTemplate, template_id)
    if t is None:
        raise not_found("Template")
    allowed = {"approved": ("draft",), "retired": ("approved", "draft")}
    if t.status not in allowed[status]:
        raise conflict("invalid_transition", f"A {t.status} template can't become {status}")
    if status == "approved" and t.created_by == actor.id:  # admins too: a review by the author is no review
        raise DomainError("second_person_required", "Another compliance owner must approve a template you wrote", 403)
    t.status = status
    if status == "approved":
        t.approved_by, t.approved_at = actor.id, clock.now()
        # One approved version per key: approving a new version retires the older one for new drafts. Policies already
        # published keep pointing at the version they used.
        for old in db.scalars(select(PolicyTemplate).where(PolicyTemplate.key == t.key, PolicyTemplate.id != t.id,
                                                           PolicyTemplate.status == "approved")):
            old.status = "retired"
    audit.record(db, actor_id=actor.id, entity_type="policy_template", entity_id=t.id, action=f"policy_template_{status}",
                 meta={"key": t.key, "version": t.version}, project_id=t.project_id)
    return t


def available_templates(db: Session, project) -> list[PolicyTemplate]:
    return list(db.scalars(select(PolicyTemplate).where(
        PolicyTemplate.status == "approved",
        (PolicyTemplate.project_id.is_(None)) | (PolicyTemplate.project_id == project.id))
        .order_by(PolicyTemplate.title)))


def _recommended(t: PolicyTemplate, project) -> bool:
    wanted = {s.lower() for s in (t.recommended_for or [])}
    have = {s.lower() for s in [*(project.mandatory_skills or []), *(project.preferred_skills or []), *(project.domains or [])]}
    return bool(wanted & have)


# --- Tier 3: project drafts and publishing --------------------------------------------------------------------------

def _compose(project, templates: list[PolicyTemplate]) -> tuple[dict, list[dict], list[cp.Finding]]:
    return cp.compose_templates(f"project:{project.id}", "draft", templates)


def _draft_templates(db: Session, project, template_ids: list[uuid.UUID]) -> tuple[list[PolicyTemplate], list[cp.Finding]]:
    """The draft's templates, and a blocking finding for each one no longer usable (retired, superseded by a newer
    approved version, or another project's). Read paths never raise for this, so the workspace stays usable and the
    draft can be fixed or discarded; save and publish refuse through the findings."""
    ids = list(dict.fromkeys(template_ids))
    rows = {t.id: t for t in db.scalars(select(PolicyTemplate).where(PolicyTemplate.id.in_(ids or [uuid.uuid4()])))}
    usable, findings = [], []
    for i in ids:
        t = rows.get(i)
        if t is not None and t.status == "approved" and t.project_id in (None, project.id):
            usable.append(t)
            continue
        label = f"{t.title} v{t.version}" if t is not None and t.project_id in (None, project.id) else "A selected template"
        findings.append(cp.Finding("template_not_available", f"template:{t.key if t else i}", str(t.version) if t else "?",
                                   "blocked", f"{label} is no longer approved for this project",
                                   "Remove it from the draft (or choose its newer version) and save again",
                                   f"template_ids.{i}"))
    return usable, findings


def revision(d: ProjectPolicyDraft) -> str:
    """A token for the draft's content: the preview shows it, and publishing must send it back unchanged, so nobody
    publishes selections they didn't preview (another owner may have saved the same draft in between)."""
    body = json.dumps({"id": str(d.id), "templates": [str(x) for x in d.template_ids or []], "applies_to": list(d.applies_to or []),
                       "notes": d.notes or "", "base": d.based_on_version}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:24]


def save_draft(db: Session, project, actor: User, template_ids: list[uuid.UUID], applies_to: list[str], notes: str,
               draft_id: uuid.UUID | None = None) -> ProjectPolicyDraft:
    """The caller holds the project row lock, so two first saves can't both create an active draft."""
    _, unavailable = _draft_templates(db, project, template_ids)
    if unavailable:
        raise DomainError("template_not_available", "Use approved templates available to this project only; anything "
                          "else needs a custom policy request", 422)
    workflows = _workflows(applies_to)
    if draft_id is not None:
        d = get_locked(db, ProjectPolicyDraft, draft_id)
        if d is None or d.project_id != project.id:
            raise not_found("Draft")
        if d.status != "draft":
            raise conflict("draft_closed", "This draft was already published or discarded")
    else:
        d = db.scalar(select(ProjectPolicyDraft).where(ProjectPolicyDraft.project_id == project.id,
                                                       ProjectPolicyDraft.status == "draft"))
    if d is None:
        # The base is fixed when the draft starts. Saving it again keeps that base, so a policy published meanwhile
        # (for example through the free-form editor) still makes publishing this draft a stale-draft conflict.
        pp = cp.latest_project_policy(db, project.id)
        d = ProjectPolicyDraft(project_id=project.id, created_by=actor.id, status="draft",
                               based_on_version=pp.version if pp else None)
        db.add(d)
    d.template_ids, d.applies_to, d.notes = list(dict.fromkeys(template_ids)), workflows, notes.strip()[:2000]
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="project_policy_draft", entity_id=d.id, action="project_policy_draft_saved",
                 meta={"template_ids": [str(x) for x in d.template_ids], "applies_to": workflows}, project_id=project.id)
    return d


def preview(db: Session, project, d: ProjectPolicyDraft) -> dict:
    """What publishing this draft would do: the validated rules, the expert-facing text, and its impact."""
    from app.modules.projects.models import ProjectMembership
    from app.modules.proposals.models import ProposalForm

    templates, unavailable = _draft_templates(db, project, d.template_ids or [])
    rules, decls, conflicts = _compose(project, templates)
    decision = _validate(f"project:{project.id}", rules, decls)
    decision.findings += unavailable + conflicts
    pp = cp.latest_project_policy(db, project.id)
    if (pp.version if pp else None) != d.based_on_version:
        decision.findings.append(cp.Finding("stale_draft", f"project:{project.id}", "draft", "blocked",
                                            f"Version {pp.version if pp else 0} was published after this draft was started",
                                            "Discard this draft and start again from the current policy", None))
    # Impact per workflow: a declaration is asked in a workflow only if its version applies there. Enforcement matches
    # declarations by (policy, version, id), so a new version asks again even when the wording is unchanged.
    changes = []
    for w in cp.WORKFLOWS:
        old = {x["id"]: x["text"] for x in (pp.declarations or [])} if cp.applies(pp, w) else {}
        new = {x["id"]: x["text"] for x in decls} if w in d.applies_to else {}
        added = sorted(k for k, t in new.items() if old.get(k) != t)
        removed = sorted(set(old) - set(new))
        if added or removed:
            changes.append({"workflow": w, "label": WORKFLOW_LABELS[w], "new_or_changed": added, "removed": removed})
    new_or_changed = sorted({k for c in changes for k in c["new_or_changed"]})
    onboarding_decls = bool(decls) and "onboarding" in d.applies_to
    active = db.scalar(select(func.count()).select_from(ProjectMembership).where(
        ProjectMembership.project_id == project.id,
        ProjectMembership.status.in_(("invited", "requirements_pending", "ready", "assigned")))) or 0
    forms = db.scalar(select(func.count()).select_from(ProposalForm).where(
        ProposalForm.project_id == project.id, ProposalForm.status == "published")) or 0
    eff = cp.effective_rules(rules)
    expert_view = [{"title": p["title"], "text": p["text"], "locked": True} for p in cp.platform_out()]
    expert_view += [{"title": t.title, "text": t.summary, "locked": False} for t in templates]
    return {
        "revision": revision(d),
        "check": decision.out(),
        "rules": rules, "effective_rules": eff, "rule_labels": cp.RULE_LABELS,
        "declarations": decls,
        "applies_to": [{"key": w, "label": WORKFLOW_LABELS[w]} for w in d.applies_to],
        "expert_preview": {"sections": expert_view,
                           "declarations": [x["text"] for x in decls],
                           "workflows": [WORKFLOW_LABELS[w] for w in d.applies_to]},
        "impact": {
            "next_version": (pp.version + 1) if pp else 1,
            "new_or_changed_declarations": new_or_changed,
            "removed_declarations": sorted({k for c in changes for k in c["removed"]}),
            "by_workflow": changes,
            "active_memberships": active, "published_proposal_forms": forms,
            # Members re-confirm whenever the new version asks onboarding declarations: identities carry the version.
            "reacknowledge": onboarding_decls,
            "history": "Earlier versions and every declaration already made stay as they were. Completed work is not "
                       "invalidated; new declarations use the new wording.",
        },
    }


def publish(db: Session, project, draft_id: uuid.UUID, actor: User, revision_token: str | None) -> ProjectPolicy:
    from app.modules.projects.models import Project

    get_locked(db, Project, project.id)  # serialises version numbers
    d = get_locked(db, ProjectPolicyDraft, draft_id)
    if d is None or d.project_id != project.id:
        raise not_found("Draft")
    if d.status != "draft":
        raise conflict("draft_closed", "This draft was already published or discarded")
    if revision_token != revision(d):
        raise conflict("draft_changed", "This draft was changed after you previewed it; review it again before publishing")
    current = cp.latest_project_policy(db, project.id)
    if (current.version if current else None) != d.based_on_version:
        raise conflict("stale_draft", "The project policy changed since this draft was made; discard it and start again")
    pv = preview(db, project, d)
    cp.enforce(cp.Decision([cp.Finding(**f) for f in pv["check"]["findings"]]),
               message="This policy can't be published until the findings are fixed")
    pp = ProjectPolicy(project_id=project.id, version=pv["impact"]["next_version"], rules=pv["rules"],
                       declarations=pv["declarations"], notes=d.notes, created_by=actor.id,
                       template_ids=list(d.template_ids), applies_to=list(d.applies_to), published_at=clock.now())
    db.add(pp)
    db.flush()
    d.status, d.published_policy_id = "published", pp.id
    audit.record(db, actor_id=actor.id, entity_type="project_policy", entity_id=pp.id, action="project_policy_published",
                 meta={"version": pp.version, "template_ids": [str(x) for x in pp.template_ids],
                       "applies_to": pp.applies_to, "impact": pv["impact"]}, project_id=project.id)
    notify_ops(db, "project_policy_published", f"{project.name}: compliance policy v{pp.version} published",
               f"Applies to {', '.join(pp.applies_to)}", "/ops/compliance", project_id=project.id)
    return pp


def discard(db: Session, project, draft_id: uuid.UUID, actor: User) -> ProjectPolicyDraft:
    d = get_locked(db, ProjectPolicyDraft, draft_id)
    if d is None or d.project_id != project.id:
        raise not_found("Draft")
    if d.status != "draft":
        raise conflict("draft_closed", "This draft was already published or discarded")
    d.status = "discarded"
    audit.record(db, actor_id=actor.id, entity_type="project_policy_draft", entity_id=d.id,
                 action="project_policy_draft_discarded", project_id=project.id)
    return d


# --- Tier 4: custom requests -------------------------------------------------------------------------------------

def request_out(r: PolicyRequest, names: dict | None = None) -> dict:
    names = names or {}
    return {"id": str(r.id), "project_id": str(r.project_id), "title": r.title, "rationale": r.rationale,
            "rules": r.rules, "declarations": r.declarations, "applies_to": list(r.applies_to or []),
            "ai_drafted": r.ai_drafted, "status": r.status, "requested_by": names.get(r.requested_by),
            "reviewed_by": names.get(r.reviewed_by), "review_note": r.review_note,
            "template_id": str(r.template_id) if r.template_id else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None}


def create_request(db: Session, project, actor: User, *, title: str, rationale: str, rules: dict,
                   declarations: list[dict], applies_to: list[str], ai_drafted: bool) -> PolicyRequest:
    cp.enforce(_validate(f"project:{project.id}", rules, declarations),
               message="This request would weaken or conflict with a safeguard; fix the findings first")
    if not rules and not declarations:
        raise DomainError("empty_request", "Describe at least one rule or declaration", 422)
    r = PolicyRequest(project_id=project.id, requested_by=actor.id, title=title.strip(), rationale=rationale.strip(),
                      rules=rules, declarations=declarations, applies_to=_workflows(applies_to), ai_drafted=ai_drafted,
                      status="pending")
    db.add(r)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="policy_request", entity_id=r.id, action="policy_request_created",
                 meta={"ai_drafted": ai_drafted}, project_id=project.id)
    notify_ops(db, "policy_request", f"Custom policy request: {r.title}", project.name, "/ops/compliance",
               project_id=None, permission="compliance.manage")
    return r


def review_request(db: Session, request_id: uuid.UUID, approve: bool, note: str, actor: User) -> PolicyRequest:
    r = get_locked(db, PolicyRequest, request_id)
    if r is None:
        raise not_found("Policy request")
    if r.status != "pending":
        raise conflict("already_reviewed", f"This request is already {r.status}")
    if r.requested_by == actor.id:
        raise DomainError("second_person_required", "Someone other than the requester must review it", 403)
    if approve:
        cp.enforce(_validate(f"project:{r.project_id}", r.rules, r.declarations))
        t = PolicyTemplate(key=f"custom_{str(r.id)[:8]}", version=1, project_id=r.project_id, title=r.title,
                           summary=r.rationale[:400], explanation=r.rationale, rules=r.rules, declarations=r.declarations,
                           applies_to=list(r.applies_to), recommended_for=[], status="approved", created_by=r.requested_by,
                           approved_by=actor.id, approved_at=clock.now())
        db.add(t)
        db.flush()
        r.template_id = t.id
    r.status, r.reviewed_by, r.reviewed_at, r.review_note = ("approved" if approve else "rejected"), actor.id, clock.now(), note.strip()
    audit.record(db, actor_id=actor.id, entity_type="policy_request", entity_id=r.id, action=f"policy_request_{r.status}",
                 project_id=r.project_id)
    notify_ops(db, "policy_request_reviewed", f"Custom policy request {r.status}: {r.title}", note[:200],
               "/ops/compliance", project_id=r.project_id)
    return r


def withdraw_request(db: Session, project, request_id: uuid.UUID, actor: User) -> PolicyRequest:
    r = get_locked(db, PolicyRequest, request_id)
    if r is None or r.project_id != project.id:
        raise not_found("Policy request")
    if r.status != "pending":
        raise conflict("already_reviewed", f"This request is already {r.status}")
    r.status = "withdrawn"
    audit.record(db, actor_id=actor.id, entity_type="policy_request", entity_id=r.id, action="policy_request_withdrawn",
                 project_id=project.id)
    return r


def _names(db: Session, ids: set) -> dict:
    """Display names for just these users (never the whole user table: experts are users too)."""
    ids = {i for i in ids if i}
    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all()) if ids else {}


# --- The workspace ------------------------------------------------------------------------------------------------

def workspace(db: Session, project, can_manage: bool) -> dict:
    from app.modules.compliance import service

    ensure_defaults(db)
    pp_rows = db.scalars(select(ProjectPolicy).where(ProjectPolicy.project_id == project.id)
                         .order_by(ProjectPolicy.version.desc())).all()
    acks = dict(db.execute(select(SubmissionDeclaration.policy_version, func.count(func.distinct(SubmissionDeclaration.user_id)))
                           .where(SubmissionDeclaration.policy_id == f"project:{project.id}")
                           .group_by(SubmissionDeclaration.policy_version)).all())
    templates = available_templates(db, project)
    by_id = {t.id: t for t in db.scalars(select(PolicyTemplate).where(PolicyTemplate.id.in_(
        {tid for p in pp_rows for tid in (p.template_ids or [])} or [uuid.uuid4()])))}
    draft = db.scalar(select(ProjectPolicyDraft).where(ProjectPolicyDraft.project_id == project.id,
                                                       ProjectPolicyDraft.status == "draft"))
    requests = db.scalars(select(PolicyRequest).where(PolicyRequest.project_id == project.id)
                          .order_by(PolicyRequest.created_at.desc())).all()
    names = _names(db, {u for r in requests for u in (r.requested_by, r.reviewed_by)})
    current = pp_rows[0] if pp_rows else None
    missing = []
    if current is None:
        missing.append("No project policy has been published yet: only the platform safeguards apply.")
    rec = [t for t in templates if _recommended(t, project) and (current is None or t.id not in (current.template_ids or []))]
    missing += [f"Recommended for this project's skills: {t.title}" for t in rec]
    return {
        "project": {"id": str(project.id), "name": project.name},
        "can_manage_templates": can_manage,
        "workflows": [{"key": w, "label": WORKFLOW_LABELS[w]} for w in cp.WORKFLOWS],
        "platform": [p | {"locked": True} for p in cp.platform_out()],
        "templates": [template_out(t, _recommended(t, project)) for t in templates],
        "current": ({**service.project_policy_out(current), "applies_to": list(current.applies_to or []),
                     "templates": [f"{by_id[t].title} v{by_id[t].version}" for t in (current.template_ids or []) if t in by_id],
                     "template_ids": [str(t) for t in (current.template_ids or [])],
                     "published_at": current.published_at.isoformat() if current.published_at else None}
                    if current else None),
        "history": [{**service.project_policy_out(p), "applies_to": list(p.applies_to or []),
                     "acknowledged_by": acks.get(str(p.version), 0),
                     "published_at": p.published_at.isoformat() if p.published_at else None} for p in pp_rows],
        "draft": ({"id": str(draft.id), "template_ids": [str(x) for x in draft.template_ids],
                   "applies_to": list(draft.applies_to), "notes": draft.notes,
                   "based_on_version": draft.based_on_version, "preview": preview(db, project, draft)} if draft else None),
        "requests": [request_out(r, names) for r in requests],
        "missing": missing,
    }


def review_queue(db: Session) -> dict:
    """Compliance owners: pending custom requests and draft templates across projects."""
    from app.modules.projects.models import Project

    ensure_defaults(db)
    reqs = db.scalars(select(PolicyRequest).where(PolicyRequest.status == "pending").order_by(PolicyRequest.created_at)).all()
    tmpls = db.scalars(select(PolicyTemplate).order_by(PolicyTemplate.key, PolicyTemplate.version.desc())).all()
    names = _names(db, {r.requested_by for r in reqs} | {u for t in tmpls for u in (t.created_by, t.approved_by)})
    pids = {r.project_id for r in reqs}
    pnames = dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(pids))).all()) if pids else {}
    return {"requests": [request_out(r, names) | {"project_name": pnames.get(r.project_id)} for r in reqs],
            "templates": [template_out(t) | {"created_by": names.get(t.created_by), "approved_by": names.get(t.approved_by)}
                          for t in tmpls]}
