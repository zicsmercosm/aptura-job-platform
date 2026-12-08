"""Minimal project-proposal workflow, separate from qualification (assessments) and task execution (work records).

- Forms are per project and versioned; a published version never changes.
- An expert may have a limited number of open proposals (draft or submitted), default two, across all projects.
- Categories can have quotas; roles can require valid passes on specific assessment versions.
- Drafts are saved on the server; profile fields can prefill allowlisted fields.
- Submission goes through the shared compliance policy service (declarations, sensitive data) and then integrity
  checks, which only raise review signals.
- Accepting a proposal records the decision only: it never creates an assessment pass, a qualification or an
  assignment."""
import math
import uuid
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import get_locked
from app.core.errors import DomainError, conflict, forbidden, not_found
from app.core.state import PROPOSAL
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.compliance import policy as cp
from app.modules.experts.models import ExpertProfile
from app.modules.notifications.service import notify, notify_ops
from app.modules.proposals.models import Proposal, ProposalForm
from app.modules.proposals.schemas import FormIn

OPEN = ("draft", "submitted")
COUNTED_FOR_QUOTA = ("submitted", "accepted")


# --- Forms (ops) -----------------------------------------------------------------------------------------------------

def _fields(body: FormIn) -> dict:
    d = body.model_dump(mode="json")
    return {k: d[k] for k in ("title", "instructions", "sections", "roles", "categories", "max_open_per_expert", "policy", "guidance")}


def policy_decision(db: Session, project_id: uuid.UUID, form_id: str, version: str, policy: dict) -> cp.Decision:
    pp = cp.current_project_policy(db, project_id, "proposals")
    parent_ids = {d["id"] for d in (pp.declarations if pp else [])}
    return cp.validate_level("proposal", f"proposal_form:{form_id}", version, policy.get("rules"), policy.get("declarations"),
                             parent=pp.rules if pp else None, parent_declaration_ids=parent_ids)


def _role_findings(db: Session, roles: list[dict], form_id: str, version: str) -> list[cp.Finding]:
    from app.modules.assessments.models import AssessmentVersion

    out = []
    for i, r in enumerate(roles):
        for j, vid in enumerate(r.get("required_assessment_version_ids") or []):
            v = db.get(AssessmentVersion, uuid.UUID(str(vid)))
            if v is None or v.status != "published":
                out.append(cp.Finding("role_requirement_unpublished", f"proposal_form:{form_id}", version, "blocked",
                                      f"Role '{r['label']}' requires an assessment version that isn't published",
                                      "Publish that assessment version or remove the requirement",
                                      f"roles.{i}.required_assessment_version_ids.{j}"))
    return out


def create_form(db: Session, project_id: uuid.UUID, body: FormIn, user: User) -> ProposalForm:
    from app.modules.projects.models import Project

    if db.get(Project, project_id) is None:
        raise not_found("Project")
    if db.scalar(select(ProposalForm.id).where(ProposalForm.project_id == project_id, ProposalForm.status == "draft")):
        raise conflict("draft_exists", "This project already has a draft proposal form; edit or publish it first")
    version = (db.scalar(select(func.max(ProposalForm.version)).where(ProposalForm.project_id == project_id)) or 0) + 1
    f = ProposalForm(project_id=project_id, version=version, status="draft", created_by=user.id, **_fields(body))
    db.add(f)
    db.flush()
    audit.record(db, actor_id=user.id, entity_type="proposal_form", entity_id=f.id, action="proposal_form_created",
                 meta={"project_id": str(project_id), "version": version})
    return f


def _draft_form(db: Session, form_id: uuid.UUID) -> ProposalForm:
    f = get_locked(db, ProposalForm, form_id)
    if f is None:
        raise not_found("Proposal form")
    if f.status != "draft":
        raise conflict("form_published", "Published forms can't change. Create a new version instead.")
    return f


def update_form(db: Session, form_id: uuid.UUID, body: FormIn, user: User) -> ProposalForm:
    f = _draft_form(db, form_id)
    for k, v in _fields(body).items():
        setattr(f, k, v)
    audit.record(db, actor_id=user.id, entity_type="proposal_form", entity_id=f.id, action="proposal_form_edited",
                 meta={"version": f.version})
    return f


def form_checks(db: Session, f: ProposalForm) -> cp.Decision:
    d = policy_decision(db, f.project_id, str(f.id), str(f.version), f.policy or {})
    d.findings += _role_findings(db, f.roles, str(f.id), str(f.version))
    return d


def publish_form(db: Session, form_id: uuid.UUID, user: User) -> ProposalForm:
    """Publication checkpoint: the form's policy can't weaken the platform or project policy, and role requirements
    must point at published assessments. The previous published version of this project's form is closed."""
    f = _draft_form(db, form_id)
    FormIn.model_validate(_fields_of(f))
    cp.enforce(form_checks(db, f), message="This form can't be published until the policy findings are fixed")
    for old in db.scalars(select(ProposalForm).where(ProposalForm.project_id == f.project_id, ProposalForm.status == "published")):
        old.status = "closed"  # existing proposals keep pointing at the version they were written against
    f.status, f.published_at, f.published_by = "published", clock.now(), user.id
    audit.record(db, actor_id=user.id, entity_type="proposal_form", entity_id=f.id, action="proposal_form_published",
                 meta={"version": f.version})
    return f


def _fields_of(f: ProposalForm) -> dict:
    return {k: getattr(f, k) for k in ("title", "instructions", "sections", "roles", "categories", "max_open_per_expert", "policy",
                                       "guidance")}


def new_version(db: Session, form_id: uuid.UUID, user: User) -> ProposalForm:
    src = db.get(ProposalForm, form_id)
    if src is None:
        raise not_found("Proposal form")
    return create_form(db, src.project_id, FormIn.model_validate(_fields_of(src)), user)


def close_form(db: Session, form_id: uuid.UUID, user: User) -> ProposalForm:
    f = get_locked(db, ProposalForm, form_id)
    if f is None:
        raise not_found("Proposal form")
    if f.status != "published":
        raise conflict("form_not_published", "Only a published form can be closed")
    f.status = "closed"
    audit.record(db, actor_id=user.id, entity_type="proposal_form", entity_id=f.id, action="proposal_form_closed")
    return f


def form_out(db: Session, f: ProposalForm, ops: bool = True) -> dict:
    out = {"id": str(f.id), "project_id": str(f.project_id), "project_name": _project_name(db, f.project_id),
           "version": f.version, "status": f.status, "title": f.title, "instructions": f.instructions,
           "sections": f.sections, "roles": [{"id": r["id"], "label": r["label"]} | (
               {"required_assessment_version_ids": r.get("required_assessment_version_ids", [])} if ops else {}) for r in f.roles],
           "categories": f.categories, "max_open_per_expert": f.max_open_per_expert,
           "guidance": f.guidance or {}, "permitted_tools": _permitted_tools(db, f),
           "deadline_passed": _deadline_passed(f),
           "published_at": f.published_at.isoformat() if f.published_at else None}
    if ops:
        out["policy"] = f.policy
        out["policy_check"] = form_checks(db, f).out()
    return out


def _deadline_passed(f: ProposalForm) -> bool:
    from datetime import date

    d = (f.guidance or {}).get("deadline")
    return bool(d) and date.fromisoformat(str(d)) < clock.now().date()


def _permitted_tools(db: Session, f: ProposalForm) -> dict:
    """What the expert may use, from the form guidance and the effective policy rules (higher levels win)."""
    pp = cp.current_project_policy(db, f.project_id, "proposals")
    rules = cp.effective_rules(pp.rules if pp else None, (f.policy or {}).get("rules"))
    return {"text": (f.guidance or {}).get("permitted_tools") or None,
            "ai_writing_prohibited": bool(rules.get("ai_written_briefs_prohibited")),
            "assistant_examples_prohibited": bool(rules.get("assistant_examples_prohibited"))}


def label_for(items: list[dict], item_id: str | None) -> str | None:
    """Human-readable label for a role or category id (ids stay internal)."""
    if item_id is None:
        return None
    return next((i["label"] for i in items if i["id"] == item_id), item_id.replace("_", " ").capitalize())


def _project_name(db: Session, project_id: uuid.UUID) -> str:
    from app.modules.projects.models import Project

    p = db.get(Project, project_id)
    return p.name if p else ""


def forms_for_project(db: Session, project_id: uuid.UUID) -> list[ProposalForm]:
    return list(db.scalars(select(ProposalForm).where(ProposalForm.project_id == project_id).order_by(ProposalForm.version)))


# --- Expert side -------------------------------------------------------------------------------------------------------

def _role(f: ProposalForm, role_id: str) -> dict:
    r = next((r for r in f.roles if r["id"] == role_id), None)
    if r is None:
        raise DomainError("unknown_role", "Choose one of the roles listed for this project", 422)
    return r


def role_findings(db: Session, f: ProposalForm, role: dict, expert_id: uuid.UUID) -> list[cp.Finding]:
    from app.modules.assessments.models import AssessmentVersion
    from app.modules.assessments.service import valid_pass

    out = []
    for vid in role.get("required_assessment_version_ids") or []:
        v = db.get(AssessmentVersion, uuid.UUID(str(vid)))
        if v is None or not valid_pass(db, expert_id, v.id):
            name = v.definition.name if v else "a required assessment"
            out.append(cp.Finding("role_qualification_missing", f"proposal_form:{f.id}", str(f.version), "blocked",
                                  f"The {role['label']} role needs a valid pass on '{name}'",
                                  "Pass that assessment first (it is a separate qualification step), or choose another role",
                                  "role"))
    return out


def _quota_finding(db: Session, f: ProposalForm, category: str | None) -> list[cp.Finding]:
    cat = next((c for c in f.categories if c["id"] == category), None)
    if not cat or not cat.get("quota"):
        return []
    used = db.scalar(select(func.count()).where(Proposal.form_id == f.id, Proposal.category == category,
                                                Proposal.status.in_(COUNTED_FOR_QUOTA))) or 0
    if used >= cat["quota"]:
        return [cp.Finding("category_quota_full", f"proposal_form:{f.id}", str(f.version), "blocked",
                           f"The '{cat['label']}' category is full ({used}/{cat['quota']})", "Choose another category",
                           "category")]
    return []


def _open_count(db: Session, expert_id: uuid.UUID, exclude: uuid.UUID | None = None) -> int:
    stmt = select(func.count()).where(Proposal.expert_id == expert_id, Proposal.status.in_(OPEN))
    if exclude:
        stmt = stmt.where(Proposal.id != exclude)
    return db.scalar(stmt) or 0


def prefill_value(expert: ExpertProfile, key: str):
    if key == "skills":
        return ", ".join(sorted(s.skill.name for s in expert.skills if getattr(s, "skill", None)))[:2000] or None
    return getattr(expert, key, None)


def open_forms(db: Session, expert: ExpertProfile) -> list[dict]:
    from app.modules.projects.models import Project

    forms = db.scalars(select(ProposalForm).join(Project, Project.id == ProposalForm.project_id)
                       .where(ProposalForm.status == "published", Project.status == "open")
                       .order_by(ProposalForm.published_at.desc())).all()
    out = []
    for f in forms:
        o = form_out(db, f, ops=False)
        o["roles"] = [{"id": r["id"], "label": r["label"],
                       "eligible": not role_findings(db, f, r, expert.id),
                       "missing": [x.explanation for x in role_findings(db, f, r, expert.id)]} for r in f.roles]
        o["categories"] = [c | _category_usage(db, f, c) for c in f.categories]
        o["open_proposals"] = {"used": _open_count(db, expert.id), "limit": f.max_open_per_expert}
        draft = db.scalar(select(Proposal).where(Proposal.form_id == f.id, Proposal.expert_id == expert.id,
                                                 Proposal.status.in_(("draft", "submitted"))).order_by(Proposal.created_at.desc()).limit(1))
        o["my_proposal"] = ({"id": str(draft.id), "status": draft.status, "progress": progress(draft)} if draft else None)
        out.append(o)
    return out


def _category_usage(db: Session, f: ProposalForm, c: dict) -> dict:
    used = db.scalar(select(func.count()).where(Proposal.form_id == f.id, Proposal.category == c["id"],
                                                Proposal.status.in_(COUNTED_FOR_QUOTA))) or 0
    quota = c.get("quota")
    return {"full": bool(quota) and used >= quota, "used": used, "remaining": None if not quota else max(quota - used, 0)}


def progress(p: Proposal) -> dict:
    required = [fl["id"] for s in p.form.sections for fl in s["fields"] if fl.get("required")]
    total = [fl["id"] for s in p.form.sections for fl in s["fields"]]

    def filled(fid):
        return p.answers.get(fid) not in (None, "", [])

    return {"required_total": len(required), "required_done": sum(1 for x in required if filled(x)),
            "fields_total": len(total), "fields_done": sum(1 for x in total if filled(x)),
            "sections": [{"id": s["id"], "title": s["title"], "done": all(filled(fl["id"]) for fl in s["fields"] if fl.get("required"))}
                         for s in p.form.sections]}


def start(db: Session, expert: ExpertProfile, form_id: uuid.UUID, role_id: str, category: str | None, actor: User) -> Proposal:
    # Serialise this expert's proposal starts so two clicks can't both pass the open-proposal limit.
    db.execute(select(ExpertProfile.id).where(ExpertProfile.id == expert.id).with_for_update(key_share=True))
    f = db.get(ProposalForm, form_id)
    if f is None or f.status != "published":
        raise not_found("Proposal form")
    existing = db.scalar(select(Proposal).where(Proposal.form_id == f.id, Proposal.expert_id == expert.id,
                                                Proposal.status == "draft"))
    if existing:
        return existing  # resume the saved draft
    if _deadline_passed(f):
        raise conflict("deadline_passed", "The deadline for this proposal form has passed")
    role = _role(f, role_id)
    if f.categories and category not in {c["id"] for c in f.categories}:
        raise DomainError("unknown_category", "Choose one of the categories listed for this project", 422)
    if not f.categories:
        category = None
    findings = role_findings(db, f, role, expert.id) + _quota_finding(db, f, category)
    used = _open_count(db, expert.id)
    if used >= f.max_open_per_expert:
        findings.append(cp.Finding("open_proposal_limit", f"proposal_form:{f.id}", str(f.version), "blocked",
                                   f"You already have {used} open proposals (the limit is {f.max_open_per_expert})",
                                   "Submit, withdraw or wait for a decision on an open proposal first", None))
    cp.enforce(cp.Decision(findings))
    answers, prefilled = {}, []
    for s in f.sections:
        for fld in s["fields"]:
            if fld.get("prefill"):
                v = prefill_value(expert, fld["prefill"])
                if v not in (None, ""):
                    answers[fld["id"]] = v
                    prefilled.append(fld["id"])
    p = Proposal(form_id=f.id, project_id=f.project_id, expert_id=expert.id, role=role["id"], category=category,
                 status="draft", answers=answers, prefilled=prefilled, draft_saved_at=clock.now())
    db.add(p)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="proposal", entity_id=p.id, expert_id=expert.id, action="proposal_started",
                 to_state="draft", meta={"form_id": str(f.id), "role": role["id"], "category": category})
    return p


def _own(db: Session, expert: ExpertProfile, proposal_id: uuid.UUID, lock: bool = False) -> Proposal:
    p = get_locked(db, Proposal, proposal_id) if lock else db.get(Proposal, proposal_id)
    if p is None or p.expert_id != expert.id:
        raise not_found("Proposal")
    return p


MAX_ANSWER_CHARS = 60000  # comfortably above the 5,000-word field maximum


def _known(f: ProposalForm, answers: dict) -> dict:
    # File fields are set by the upload endpoint only, never from a client's answers.
    ids = {fld["id"] for s in f.sections for fld in s["fields"] if fld["type"] != "file"}
    out = {}
    for k, v in answers.items():
        if k not in ids:
            continue
        if isinstance(v, str):
            if len(v) > MAX_ANSWER_CHARS:  # refuse rather than keep a prefix: ops must see what the expert reviewed
                raise DomainError("answer_too_long", f"An answer is over {MAX_ANSWER_CHARS} characters", 422)
        elif isinstance(v, list):
            v = [str(x)[:300] for x in v[:30]]
        elif isinstance(v, float) and not math.isfinite(v):
            v = None
        out[k] = v
    return out


def save_draft(db: Session, expert: ExpertProfile, proposal_id: uuid.UUID, answers: dict) -> Proposal:
    p = _own(db, expert, proposal_id, lock=True)
    if p.status != "draft":
        raise conflict("not_draft", "Only a draft can be edited")
    p.answers = {**p.answers, **_known(p.form, answers)}
    p.draft_saved_at = clock.now()
    return p


def validate_answers(f: ProposalForm, answers: dict) -> list[cp.Finding]:
    pid, ver = f"proposal_form:{f.id}", str(f.version)
    out = []

    def bad(fid, msg, fix):
        out.append(cp.Finding("invalid_answer", pid, ver, "blocked", msg, fix, f"answers.{fid}"))

    for s in f.sections:
        for fld in s["fields"]:
            fid, a, label = fld["id"], answers.get(fld["id"]), fld["label"]
            empty = a is None or (isinstance(a, str) and not a.strip()) or (isinstance(a, list) and not a)
            if empty:
                if fld.get("required"):
                    bad(fid, f"'{label}' is required", "Fill it in")
                continue
            t = fld["type"]
            if t in ("short_text", "long_text"):
                if not isinstance(a, str):
                    bad(fid, f"'{label}' must be text", "Enter text")
                elif fld.get("max_words") and len(a.split()) > fld["max_words"]:
                    bad(fid, f"'{label}' is over {fld['max_words']} words", "Shorten it")
            elif t == "numeric":
                try:
                    val = float(a)
                    ok = math.isfinite(val)
                except (TypeError, ValueError, OverflowError):
                    ok = False
                if not ok:
                    bad(fid, f"'{label}' must be a number", "Enter a number")
                elif (fld.get("min") is not None and val < fld["min"]) or (fld.get("max") is not None and val > fld["max"]):
                    bad(fid, f"'{label}' must be between {fld.get('min')} and {fld.get('max')}", "Enter a value in range")
            elif t == "file":
                if not isinstance(a, str):
                    bad(fid, f"'{label}': upload a file", "Upload the file again")
            elif t == "url":
                try:
                    u = urlparse(str(a).strip())
                    _ = u.port
                    ok = u.scheme in ("http", "https") and bool(u.netloc) and len(str(a)) <= 2000
                except ValueError:
                    ok = False
                if not ok:
                    bad(fid, f"'{label}' must be an http(s) link", "Enter a full link starting with https://")
            else:
                ids = {o["id"] for o in fld["options"]}
                picked = a if isinstance(a, list) else [a]
                if t == "single_select" and isinstance(a, list):
                    bad(fid, f"'{label}' takes one choice", "Choose one option")
                elif not all(isinstance(x, str) and x in ids for x in picked):
                    bad(fid, f"'{label}': choose from the listed options", "Choose a listed option")
    return out


def _texts(f: ProposalForm, answers: dict) -> dict[str, str]:
    return {f"answers.{fld['id']}": str(answers.get(fld["id"]) or "") for s in f.sections for fld in s["fields"]
            if fld["type"] in ("short_text", "long_text")}


def required_declarations(db: Session, p: Proposal) -> list[cp.Declaration]:
    return cp.proposal_declarations(db, p.form)


def submit(db: Session, expert: ExpertProfile, proposal_id: uuid.UUID, answers: dict | None, declarations: list[str],
           actor: User) -> Proposal:
    p = _own(db, expert, proposal_id, lock=True)
    PROPOSAL.assert_can(p.status, "submitted")
    f = get_locked(db, ProposalForm, p.form_id)  # quota counts are taken under the form lock
    if f.status != "published":
        raise conflict("form_closed", "This proposal form is closed; your draft is kept")
    if _deadline_passed(f):
        raise conflict("deadline_passed", "The deadline for this proposal form has passed; your draft is kept")
    if answers is not None:
        p.answers = {**p.answers, **_known(f, answers)}
        p.draft_saved_at = clock.now()
    required = required_declarations(db, p)
    decision = cp.submission_check(required, declarations, _texts(f, p.answers))
    decision.findings += validate_answers(f, p.answers) + role_findings(db, f, _role(f, p.role), expert.id) + _quota_finding(db, f, p.category)
    if decision.outcome == "blocked":
        db.commit()  # keep the expert's input as a saved draft, then report what to fix
        raise cp.policy_error(decision, "Your draft is saved. Fix the highlighted items, then submit again.")
    p.status, p.submitted_at = "submitted", clock.now()
    cp.record_declarations(db, actor.id, "proposal", p.id, required)
    audit.record(db, actor_id=actor.id, entity_type="proposal", entity_id=p.id, expert_id=expert.id, action="proposal_submitted",
                 from_state="draft", to_state="submitted", meta={"declarations": [d.key for d in required]})
    from app.modules.integrity import service as integrity

    integrity.check_proposal(db, p)
    notify_ops(db, "proposal_submitted", f"Proposal submitted: {f.title}", expert.full_name, f"/ops/proposals/{p.id}",
               project_id=p.project_id)
    return p


def withdraw(db: Session, expert: ExpertProfile, proposal_id: uuid.UUID, actor: User) -> Proposal:
    p = _own(db, expert, proposal_id, lock=True)
    prev = p.status
    PROPOSAL.assert_can(prev, "withdrawn")
    p.status = "withdrawn"
    audit.record(db, actor_id=actor.id, entity_type="proposal", entity_id=p.id, expert_id=expert.id,
                 action="proposal_withdrawn", from_state=prev, to_state="withdrawn")
    return p


def decide(db: Session, proposal_id: uuid.UUID, outcome: str, reason: str, actor: User) -> Proposal:
    """Records the decision only. No assessment pass, qualification or assignment is created."""
    p = get_locked(db, Proposal, proposal_id)
    if p is None:
        raise not_found("Proposal")
    if outcome == "rejected" and len(reason.strip()) < 10:
        raise DomainError("reason_required", "Give the expert a reason (10+ characters)", 422)
    PROPOSAL.assert_can(p.status, outcome)
    p.status, p.decided_by, p.decided_at, p.decision_reason = outcome, actor.id, clock.now(), reason.strip() or None
    audit.record(db, actor_id=actor.id, entity_type="proposal", entity_id=p.id, expert_id=p.expert_id,
                 action=f"proposal_{outcome}", from_state="submitted", to_state=outcome, reason=reason.strip() or None)
    e = db.get(ExpertProfile, p.expert_id)
    notify(db, e.user_id, "proposal_decided", f"Proposal {outcome}: {p.form.title}",
           (reason.strip() or "")[:200], f"/expert/proposals/{p.id}")
    return p


def proposal_out(db: Session, p: Proposal, ops: bool = False) -> dict:
    out = {"id": str(p.id), "form_id": str(p.form_id), "project_id": str(p.project_id), "title": p.form.title,
           "project_name": _project_name(db, p.project_id), "form_version": p.form.version, "role": p.role,
           "category": p.category, "role_label": label_for(p.form.roles, p.role),
           "category_label": label_for(p.form.categories, p.category), "progress": progress(p),
           "files": [_file_out(x) for x in _files(db, p.id)
                     if not ops or is_selected(p, x)],
           "status": p.status, "answers": p.answers, "prefilled": p.prefilled,
           "draft_saved_at": p.draft_saved_at.isoformat() if p.draft_saved_at else None,
           "submitted_at": p.submitted_at.isoformat() if p.submitted_at else None,
           "decided_at": p.decided_at.isoformat() if p.decided_at else None, "decision_reason": p.decision_reason}
    if ops:
        e = db.get(ExpertProfile, p.expert_id)
        out |= {"expert_id": str(p.expert_id), "expert_name": e.full_name if e else None}
    return out


def mine(db: Session, expert: ExpertProfile) -> list[Proposal]:
    return list(db.scalars(select(Proposal).where(Proposal.expert_id == expert.id).order_by(Proposal.created_at.desc())))


def ops_list(db: Session, status: str | None, form_id: uuid.UUID | None, where=None) -> list[Proposal]:
    # Only proposals that were submitted at some point: a draft withdrawn before submission stays private.
    stmt = select(Proposal).where(Proposal.status != "draft", Proposal.submitted_at.is_not(None)).order_by(Proposal.submitted_at.desc()).limit(300)
    if where is not None:
        stmt = stmt.where(where)
    if status:
        stmt = stmt.where(Proposal.status == status)
    if form_id:
        stmt = stmt.where(Proposal.form_id == form_id)
    return list(db.scalars(stmt))


def ensure_not_draft_for_ops(p: Proposal) -> None:
    if p.status == "draft" or p.submitted_at is None:
        raise forbidden("Drafts are private to the expert until submitted")


# --- File fields (reuses the practical-assessment upload checks and private storage) ----------------------------------

MAX_FILES_PER_FIELD = 3


def _files(db: Session, proposal_id: uuid.UUID) -> list:
    from app.modules.proposals.models import ProposalFile

    return list(db.scalars(select(ProposalFile).where(ProposalFile.proposal_id == proposal_id).order_by(ProposalFile.created_at)))


def _file_out(f) -> dict:
    return {"id": str(f.id), "field_id": f.field_id, "filename": f.filename, "size_bytes": f.size_bytes,
            "download": f"/api/v1/proposal-files/{f.id}/download"}


def upload_file(db: Session, expert: ExpertProfile, proposal_id: uuid.UUID, field_id: str, filename: str, data: bytes):
    from app.integrations.storage import get_storage
    from app.modules.assessments.files import check_upload, safe_filename
    from app.modules.proposals.models import ProposalFile

    p = _own(db, expert, proposal_id, lock=True)
    if p.status != "draft":
        raise conflict("not_draft", "Files can only be added to a draft")
    fld = next((fl for s in p.form.sections for fl in s["fields"] if fl["id"] == field_id), None)
    if fld is None or fld["type"] != "file":
        raise DomainError("not_a_file_field", "This field doesn't take a file", 422)
    count = db.scalar(select(func.count()).where(ProposalFile.proposal_id == p.id, ProposalFile.field_id == field_id)) or 0
    if count >= MAX_FILES_PER_FIELD:
        raise conflict("too_many_files", f"Up to {MAX_FILES_PER_FIELD} uploads per field; the latest one is submitted")
    content_type, digest = check_upload(filename, data, fld.get("allowed_types") or None)
    f = ProposalFile(id=uuid.uuid4(), proposal_id=p.id, field_id=field_id, filename=safe_filename(filename),
                     content_type=content_type, sha256=digest, size_bytes=len(data), storage_key="")
    f.storage_key = f"proposals/{p.id}/{f.id}"
    get_storage().put(f.storage_key, data, content_type)
    db.add(f)
    p.answers = {**p.answers, field_id: str(f.id)}
    p.draft_saved_at = clock.now()
    db.flush()
    audit.record(db, actor_id=expert.user_id, entity_type="proposal", entity_id=p.id, expert_id=expert.id,
                 action="proposal_file_uploaded", meta={"field_id": field_id, "size": len(data)})
    return f


def is_selected(p, f) -> bool:
    """A file counts as part of the proposal only when its own file field selects it (text answers can hold any value,
    so matching any answer is not enough; a replaced upload stays private to the author)."""
    return str((p.answers or {}).get(f.field_id) or "") == str(f.id)
