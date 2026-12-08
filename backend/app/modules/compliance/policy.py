"""Shared compliance policy service.

One module answers "may this happen?" for every workflow: assessment and proposal publication, assessment start,
submission (assessments and proposals), onboarding onto a project and staffing. Both portals, the builders and the
assistant call it; nothing else decides compliance.

- Policies form a hierarchy: platform-mandatory > project > assessment > proposal. A lower level can add rules and
  declarations but can never switch off a platform-mandatory safeguard or a stricter rule set above it.
- Every policy has a version. Findings and declarations name the policy id and version they were made against.
- A check returns findings with one of four outcomes: allowed, warning, human_review, blocked.
- Findings are structured (stable code, policy id and version, severity, affected field, explanation, resolution) so
  the UI can show them next to the field and the user's input is kept.
- AI never creates or changes a policy here. The ops assistant may explain these findings; it can't add to them.
"""
import hashlib
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import DomainError

OUTCOMES = ("allowed", "warning", "human_review", "blocked")  # in increasing severity
LEVELS = ("platform", "project", "assessment", "proposal")


@dataclass(frozen=True)
class Declaration:
    id: str
    policy_id: str
    policy_version: str
    text: str

    @property
    def key(self) -> str:
        # The version is part of the key, so a confirmation given on an older screen never counts for newer text.
        return f"{self.policy_id}@{self.policy_version}#{self.id}"

    def out(self) -> dict:
        return {"key": self.key, "id": self.id, "policy_id": self.policy_id, "policy_version": self.policy_version,
                "text": self.text}


@dataclass(frozen=True)
class PlatformPolicy:
    id: str
    version: str
    title: str
    text: str
    rule: str  # the rule key this policy protects; lower levels can't set it to false
    declaration: str | None = None  # declaration text required at every submission, if any


PLATFORM_POLICIES: tuple[PlatformPolicy, ...] = (
    PlatformPolicy(
        "platform.independent_work", "2026-12-1", "Independent work",
        "Assessments and proposals must be the expert's own work. During an assessment, or while drafting a proposal for "
        "a project that prohibits AI-written briefs, the support assistant does not help with the content.",
        "independent_work",
        "I completed this myself. I did not get help from another person, and I did not share the questions or my answers."),
    PlatformPolicy(
        "platform.confidentiality", "2026-12-1", "Confidentiality",
        "Assessment questions, project materials and other experts' work stay confidential and are not reused outside "
        "Aptura.",
        "confidentiality",
        "I will keep the questions, project materials and other experts' work confidential and won't reuse them outside Aptura."),
    PlatformPolicy(
        "platform.sensitive_data", "2026-12-1", "No sensitive personal data in submissions",
        "Submissions must not contain banking details, payment card numbers or identity document numbers. Answers are "
        "checked before they are submitted, and a match blocks the submission until it is removed.",
        "sensitive_data_check"),
    PlatformPolicy(
        "platform.human_decision", "2026-12-1", "People make the decisions",
        "AI output and integrity signals are suggestions for a reviewer. A person decides every pass, fail, acceptance and "
        "violation; no detector or model result changes a score, a status or a matching rank on its own.",
        "human_decision"),
)
PLATFORM_BY_ID = {p.id: p for p in PLATFORM_POLICIES}
PROTECTED_RULES = {p.rule: p for p in PLATFORM_POLICIES}
# Rules where true is the stricter setting. Lower levels may only turn them on.
# assistant_examples_prohibited: during independent work the support assistant gives no generated examples at all
# (ops-approved examples are still shown). assistant_model_prohibited: during independent work no model is called;
# the assistant answers only from the approved page, procedure and policy text and offers a person.
OPTIONAL_RULES = ("ai_written_briefs_prohibited", "assistant_examples_prohibited", "assistant_model_prohibited")
RULE_KEYS = set(PROTECTED_RULES) | set(OPTIONAL_RULES)
RULE_LABELS = {"independent_work": "Independent work", "confidentiality": "Confidentiality",
               "sensitive_data_check": "Sensitive-data check", "human_decision": "Human decisions",
               "ai_written_briefs_prohibited": "AI-written briefs prohibited",
               "assistant_examples_prohibited": "No generated examples from the assistant during independent work",
               "assistant_model_prohibited": "No AI model in the assistant during independent work"}
PLATFORM_RULES = {k: True for k in PROTECTED_RULES} | {k: False for k in OPTIONAL_RULES}

NO_AI_BRIEF = ("I wrote this myself. I did not use an AI tool to write or rewrite it.")


@dataclass
class Finding:
    code: str
    policy_id: str
    policy_version: str
    severity: str  # one of OUTCOMES, never "allowed"
    explanation: str
    resolution: str
    field: str | None = None
    refs: list[str] | None = None  # ids of the records behind the finding (e.g. the confirmed violations reviewed)

    def out(self) -> dict:
        return asdict(self)


@dataclass
class Decision:
    findings: list[Finding] = field(default_factory=list)

    @property
    def outcome(self) -> str:
        return max((f.severity for f in self.findings), key=OUTCOMES.index, default="allowed")

    def out(self) -> dict:
        return {"outcome": self.outcome, "findings": [f.out() for f in self.findings]}


def policy_error(decision: Decision, message: str | None = None) -> DomainError:
    blocked = decision.outcome == "blocked"
    code = "policy_blocked" if blocked else "policy_review_required"
    msg = message or ("This can't go ahead: " if blocked else "A person must review this first: ") + "; ".join(
        f.explanation for f in decision.findings if f.severity in ("blocked", "human_review"))[:900]
    return DomainError(code, msg, 409, findings=[f.out() for f in decision.findings])


def enforce(decision: Decision, *, override_reason: str | None = None, message: str | None = None) -> list[dict]:
    """Raise for blocked findings; for human_review findings, require an override reason (audited by the caller).
    Returns the warnings (and reviewed findings) for the response."""
    if decision.outcome == "blocked":
        raise policy_error(decision, message)
    if decision.outcome == "human_review" and len((override_reason or "").strip()) < 10:
        raise policy_error(decision, message)
    return [f.out() for f in decision.findings]


# --- Hierarchy -----------------------------------------------------------------------------------------------------

def effective_rules(*levels: dict | None) -> dict:
    """Platform defaults, then each level in order (higher first). True only ever wins."""
    out = dict(PLATFORM_RULES)
    for rules in levels:
        for k, v in (rules or {}).items():
            if k in RULE_KEYS and v:
                out[k] = True
    return out


def validate_level(level: str, policy_id: str, version: str, rules: dict | None, declarations: list[dict] | None,
                   parent: dict | None = None, parent_declaration_ids: set[str] | None = None) -> Decision:
    """Checks a policy before it is saved or published: known rules only, nothing that weakens a platform-mandatory
    safeguard or a stricter parent, and no declaration that shadows a platform or parent declaration."""
    if level not in LEVELS[1:]:
        raise ValueError(level)
    findings: list[Finding] = []
    parent_eff = effective_rules(parent)
    for k, v in (rules or {}).items():
        if k not in RULE_KEYS:
            findings.append(Finding("unknown_rule", policy_id, version, "blocked", f"'{k}' is not a known policy rule",
                                    f"Use one of: {', '.join(sorted(RULE_KEYS))}", f"rules.{k}"))
        elif not isinstance(v, bool):
            findings.append(Finding("invalid_rule_value", policy_id, version, "blocked", f"'{k}' must be true or false",
                                    "Set the rule to true or remove it", f"rules.{k}"))
        elif v is False and k in PROTECTED_RULES:
            p = PROTECTED_RULES[k]
            findings.append(Finding("weakens_mandatory_policy", p.id, p.version, "blocked",
                                    f"{RULE_LABELS[k]} is platform-mandatory and can't be switched off at {level} level",
                                    "Remove this rule; the platform safeguard always applies", f"rules.{k}"))
        elif v is False and parent_eff.get(k):
            findings.append(Finding("weakens_parent_policy", policy_id, version, "blocked",
                                    f"{RULE_LABELS[k]} is required by a higher-level policy and can't be relaxed here",
                                    "Remove this rule or change the higher-level policy", f"rules.{k}"))
    reserved = {p.rule for p in PLATFORM_POLICIES} | {"no_ai_written_brief", "permitted_tools"} | (parent_declaration_ids or set())
    seen: set[str] = set()
    for i, d in enumerate(declarations or []):
        did = str(d.get("id", ""))
        if did in reserved or did in seen:
            findings.append(Finding("declaration_conflict", policy_id, version, "blocked",
                                    f"Declaration id '{did}' is already used by a platform or higher-level declaration",
                                    "Give the declaration a different id", f"declarations.{i}.id"))
        seen.add(did)
    return Decision(findings)


# Most project declarations one published version may require. Every submission form accepts far more keys than the
# platform, project and form declarations together can reach (see proposals/schemas.py SubmitIn), so a composed policy
# can always be confirmed in full; nothing required is ever dropped to fit.
MAX_PROJECT_DECLARATIONS = 20
# One interview can count for several projects, each with up to MAX_PROJECT_DECLARATIONS of its own.
MAX_INTERVIEW_DECLARATIONS = 200


def compose_templates(policy_id: str, version: str, templates: list) -> tuple[dict, list[dict], list[Finding]]:
    """Combine approved templates into one project rule set. Rules: stricter wins. Declarations: the same id must
    carry the same wording in every template that uses it; the composed set must stay within
    MAX_PROJECT_DECLARATIONS. The result is still checked with validate_level before it is saved or published."""
    rules: dict = {}
    decls: dict[str, dict] = {}
    findings: list[Finding] = []
    for t in templates:
        for k, v in (t.rules or {}).items():
            rules[k] = bool(rules.get(k)) or bool(v)
        for d in t.declarations or []:
            if d["id"] in decls and decls[d["id"]]["text"] != d["text"]:
                findings.append(Finding("declaration_conflict", f"template:{t.key}", str(t.version), "blocked",
                                        f"Two templates use the declaration id '{d['id']}' with different wording",
                                        "Remove one of the templates", f"declarations.{d['id']}"))
            decls.setdefault(d["id"], {"id": d["id"], "text": d["text"]})
    if len(decls) > MAX_PROJECT_DECLARATIONS:
        findings.append(Finding("too_many_declarations", policy_id, version, "blocked",
                                f"This policy would ask experts {len(decls)} declarations; the most is {MAX_PROJECT_DECLARATIONS}",
                                "Remove a template, or combine declarations in a custom request", "declarations"))
    return rules, list(decls.values()), findings


# --- Required declarations -------------------------------------------------------------------------------------------

WORKFLOWS = ("proposals", "assessments", "interviews", "onboarding", "staffing")


def latest_project_policy(db: Session, project_id: uuid.UUID | None):
    """The project's latest published version, whatever it applies to: for version bookkeeping and display only.
    Enforcement uses current_project_policy with the workflow being checked."""
    from app.modules.compliance.models import ProjectPolicy

    if project_id is None:
        return None
    return db.scalar(select(ProjectPolicy).where(ProjectPolicy.project_id == project_id)
                     .order_by(ProjectPolicy.version.desc()).limit(1))


def applies(pp, workflow: str) -> bool:
    return pp is not None and (pp.applies_to is None or workflow in pp.applies_to)


def current_project_policy(db: Session, project_id: uuid.UUID | None, workflow: str):
    """The project's current policy version if it applies to this workflow (each version says which of WORKFLOWS it
    covers). The workflow is required, so no enforcement path can apply a policy to a workflow it doesn't cover.
    Platform safeguards apply everywhere regardless."""
    if workflow not in WORKFLOWS:
        raise ValueError(workflow)
    pp = latest_project_policy(db, project_id)
    return pp if applies(pp, workflow) else None


def _platform_declarations() -> list[Declaration]:
    return [Declaration(p.rule, p.id, p.version, p.declaration) for p in PLATFORM_POLICIES if p.declaration]


def _extra(policy_id: str, version: str, items: list[dict] | None) -> list[Declaration]:
    return [Declaration(str(d["id"]), policy_id, version, str(d["text"])) for d in (items or []) if d.get("id") and d.get("text")]


def project_declarations(db: Session, project_id: uuid.UUID, workflows: tuple[str, ...] = ("onboarding",)) -> list[Declaration]:
    """What an expert declares on a project: confidentiality plus the project's own declarations, if the current
    version applies to any of these workflows. Joining the project (onboarding) is the default; accepting a staffing
    offer passes ("onboarding", "staffing"), so a staffing-only policy is confirmed before extra hours are accepted."""
    pp = latest_project_policy(db, project_id)
    conf = PLATFORM_BY_ID["platform.confidentiality"]
    out = [Declaration(conf.rule, conf.id, conf.version, conf.declaration)]
    if any(applies(pp, w) for w in workflows):
        out += _extra(f"project:{project_id}", str(pp.version), pp.declarations)
    return out


def declaration_in_view(d: Declaration, scope) -> bool:
    """Whether an ops scope may see a project declaration (platform declarations are visible to everyone; scope None is
    the expert's own view, which shows all of them)."""
    if scope is None or not d.policy_id.startswith("project:"):
        return True
    try:
        return scope.in_view(uuid.UUID(d.policy_id.split(":", 1)[1]))
    except ValueError:
        return False


def interview_declarations(db: Session, project_ids) -> list[Declaration]:
    """What an expert confirms before starting an interview: the declarations of each project the interview counts for
    whose current policy version applies to interviews. Interviews outside any project ask for none."""
    out: list[Declaration] = []
    for pid in dict.fromkeys(p for p in project_ids if p is not None):
        pp = current_project_policy(db, pid, "interviews")
        if pp:
            out += _extra(f"project:{pid}", str(pp.version), pp.declarations)
    return out


def interview_start_check(db: Session, user_id: uuid.UUID, session, project_ids, given: list[str] | None) -> None:
    """Before an interview starts: every outstanding interview declaration must be ticked (422 with findings
    otherwise). Confirmed ones are recorded against the session, at the policy version the expert saw."""
    outstanding = declared(db, "interview", session.id, interview_declarations(db, project_ids))
    enforce(Decision(missing_declarations(outstanding, given)))
    record_declarations(db, user_id, "interview", session.id, outstanding)


def assessment_declarations(db: Session, version, project_ids: list[uuid.UUID] | None = None) -> list[Declaration]:
    """Declarations for an assessment version, plus those of every project that uses it for this expert: the strictest
    combination applies, so the order in which memberships were created can never drop a project's rule."""
    policy = version.policy or {}
    pid, pver = f"assessment:{version.id}", str(version.version)
    out = _platform_declarations()
    if policy.get("permitted_tools"):
        out.append(Declaration("permitted_tools", pid, pver,
                               "I followed the permitted-tools rules for this assessment: " + str(policy["permitted_tools"])[:300]))
    pps = [pp for pp in (current_project_policy(db, x, "assessments") for x in dict.fromkeys(project_ids or [])) if pp]
    if any(effective_rules(pp.rules, policy.get("rules")).get("ai_written_briefs_prohibited") for pp in pps) or \
            effective_rules(None, policy.get("rules")).get("ai_written_briefs_prohibited"):
        out.append(Declaration("no_ai_written_brief", pid, pver, NO_AI_BRIEF))
    for pp in pps:
        out += _extra(f"project:{pp.project_id}", str(pp.version), pp.declarations)
    out += _extra(pid, pver, policy.get("declarations"))
    return out


def proposal_declarations(db: Session, form) -> list[Declaration]:
    pp = current_project_policy(db, form.project_id, "proposals")
    pid, pver = f"proposal_form:{form.id}", str(form.version)
    out = _platform_declarations()
    if effective_rules(pp.rules if pp else None, (form.policy or {}).get("rules")).get("ai_written_briefs_prohibited"):
        pol = f"project:{form.project_id}"
        out.append(Declaration("no_ai_written_brief", pol, str(pp.version) if pp else "0", NO_AI_BRIEF))
    if pp:
        out += _extra(f"project:{form.project_id}", str(pp.version), pp.declarations)
    out += _extra(pid, pver, (form.policy or {}).get("declarations"))
    return out


def missing_declarations(required: list[Declaration], given: list[str] | None) -> list[Finding]:
    given_set = set(given or [])
    return [Finding("declaration_required", d.policy_id, d.policy_version, "blocked",
                    f"Required declaration not confirmed: {d.text}", "Read and tick the declaration, then submit again",
                    f"declarations.{d.key}") for d in required if d.key not in given_set]


def record_declarations(db: Session, user_id: uuid.UUID, subject_type: str, subject_id: uuid.UUID,
                        required: list[Declaration]) -> None:
    from app.modules.compliance.models import SubmissionDeclaration

    now = clock.now()
    for d in required:
        exists = db.scalar(select(SubmissionDeclaration.id).where(
            SubmissionDeclaration.subject_type == subject_type, SubmissionDeclaration.subject_id == subject_id,
            SubmissionDeclaration.policy_id == d.policy_id, SubmissionDeclaration.policy_version == d.policy_version,
            SubmissionDeclaration.declaration_id == d.id))
        if exists:
            continue
        try:  # a concurrent request may record the same declaration first: that is the same fact, not an error
            with db.begin_nested():
                db.add(SubmissionDeclaration(user_id=user_id, subject_type=subject_type, subject_id=subject_id,
                                             policy_id=d.policy_id, policy_version=d.policy_version, declaration_id=d.id,
                                             text_sha256=hashlib.sha256(d.text.encode()).hexdigest(), declared_at=now))
        except IntegrityError:
            pass


def declared(db: Session, subject_type: str, subject_id: uuid.UUID, required: list[Declaration]) -> list[Declaration]:
    """The required declarations not yet made for this subject (at the exact policy version)."""
    from app.modules.compliance.models import SubmissionDeclaration

    rows = db.execute(select(SubmissionDeclaration.policy_id, SubmissionDeclaration.policy_version,
                             SubmissionDeclaration.declaration_id).where(
        SubmissionDeclaration.subject_type == subject_type, SubmissionDeclaration.subject_id == subject_id)).all()
    have = {tuple(r) for r in rows}
    return [d for d in required if (d.policy_id, d.policy_version, d.id) not in have]


# --- Content checks --------------------------------------------------------------------------------------------------

_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,3})?\b")
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_ID_DOC = re.compile(r"\b(passport|national insurance|social security|driver'?s licen[cs]e)\s*(number|no\.?|#)?\s*[:#]?\s*(?=[A-Z0-9]*\d)[A-Z0-9]{6,12}\b", re.I)
_SORT_CODE = re.compile(r"\bsort\s*code\b[^\n]{0,20}\b\d{2}-?\d{2}-?\d{2}\b", re.I)


def _iban_ok(s: str) -> bool:
    s = s.replace(" ", "")
    if not 15 <= len(s) <= 34:
        return False
    digits = "".join(str(int(c, 36)) for c in s[4:] + s[:4])
    return int(digits) % 97 == 1


def _luhn(s: str) -> bool:
    d = [int(c) for c in s if c.isdigit()]
    if not 13 <= len(d) <= 19:
        return False
    total = 0
    for i, n in enumerate(reversed(d)):
        if i % 2:
            n = n * 2 - 9 if n * 2 > 9 else n * 2
        total += n
    return total % 10 == 0


def sensitive_data_findings(texts: dict[str, str]) -> list[Finding]:
    """Deterministic, local checks only (nothing is sent anywhere). The matched value is never echoed back."""
    p = PLATFORM_BY_ID["platform.sensitive_data"]
    out = []
    for fld, text in texts.items():
        t = str(text or "")
        kinds = []
        if any(_iban_ok(m.group(0)) for m in _IBAN.finditer(t.upper())):
            kinds.append("a bank account number (IBAN)")
        if _SORT_CODE.search(t):
            kinds.append("bank sort code details")
        if any(_luhn(m.group(0)) for m in _CARD.finditer(t)):
            kinds.append("a payment card number")
        if _ID_DOC.search(t):
            kinds.append("an identity document number")
        for k in kinds:
            out.append(Finding("sensitive_data_detected", p.id, p.version, "blocked",
                               f"This answer appears to contain {k}", "Remove it; Aptura never needs it in a submission",
                               fld))
    return out


def submission_check(required: list[Declaration], given: list[str] | None, texts: dict[str, str]) -> Decision:
    return Decision(missing_declarations(required, given) + sensitive_data_findings(texts))


# --- Independent work (the support assistant) -------------------------------------------------------------------------

def independent_work_items(db: Session, expert_id: uuid.UUID) -> list[dict]:
    """Every piece of independent work the expert has open, read from the database so the restriction holds across
    pages, tabs, conversations and sessions. Independent work is platform-mandatory for assessments and interviews:
    an attempt in progress counts (even past its deadline, since a late submission is still accepted), and so does an
    interview in progress until its server deadline and grace period end (after that it takes no more answers).
    A draft proposal counts when its project or form prohibits AI-written briefs. Each item carries the effective
    rules, so a stricter project setting (no generated examples, no model) applies."""
    from app.modules.assessments.models import AssessmentAttempt
    from app.modules.interviews.models import InterviewSession
    from app.modules.proposals.models import Proposal

    items: list[dict] = []
    for a in db.scalars(select(AssessmentAttempt).where(AssessmentAttempt.expert_id == expert_id,
                                                         AssessmentAttempt.status == "in_progress")).all():
        from app.modules.assessments.service import attempt_project_ids

        pids = attempt_project_ids(db, a)
        rules = effective_rules(*[(lambda pp: pp.rules if pp else None)(current_project_policy(db, pid, "assessments")) for pid in pids],
                                (a.version.policy or {}).get("rules"))
        items.append({"kind": "assessment", "id": a.id, "project_ids": pids, "rules": rules})
    from app.modules.interviews.service import GRACE_SECONDS

    for s in db.scalars(select(InterviewSession).where(InterviewSession.expert_id == expert_id,
                                                        InterviewSession.status == "in_progress")).all():
        if s.deadline_at and clock.now() > s.deadline_at + timedelta(seconds=GRACE_SECONDS):
            continue  # time is up: the attempt can't take answers any more (it is finalised on its next read or review)
        pids = _interview_project_ids(db, s)
        items.append({"kind": "interview", "id": s.id, "project_ids": pids, "rules": effective_rules(
            *[(lambda pp: pp.rules if pp else None)(current_project_policy(db, pid, "interviews")) for pid in pids])})
    for p in db.scalars(select(Proposal).where(Proposal.expert_id == expert_id, Proposal.status == "draft")).all():
        pp = current_project_policy(db, p.project_id, "proposals")
        rules = effective_rules(pp.rules if pp else None, (p.form.policy or {}).get("rules"))
        if rules.get("ai_written_briefs_prohibited"):
            items.append({"kind": "proposal", "id": p.id, "project_ids": [p.project_id], "rules": rules})
    return items


def _interview_project_ids(db: Session, s) -> list[uuid.UUID]:
    """Projects whose rules apply to an interview session: its own membership, plus every project or project job whose
    open, not withdrawn, requirement on this version the session can satisfy. A standalone catalogue start has none (platform rules)."""
    from app.modules.applications.models import Application
    from app.modules.interviews.models import InterviewRequirement
    from app.modules.jobs.models import Job
    from app.modules.projects.models import ProjectMembership

    pids: list[uuid.UUID] = []
    if s.membership_id:
        m = db.get(ProjectMembership, s.membership_id)
        if m:
            pids.append(m.project_id)
    if s.version_id:
        pids += db.scalars(select(ProjectMembership.project_id).join(
            InterviewRequirement, InterviewRequirement.membership_id == ProjectMembership.id).where(
            ProjectMembership.expert_id == s.expert_id, InterviewRequirement.version_id == s.version_id,
            InterviewRequirement.status != "withdrawn",
            ProjectMembership.status.in_(("invited", "requirements_pending", "ready")))).all()
        pids += [p for p in db.scalars(select(Job.project_id).join(Application, Application.job_id == Job.id).join(
            InterviewRequirement, InterviewRequirement.application_id == Application.id).where(
            Application.expert_id == s.expert_id, InterviewRequirement.version_id == s.version_id,
            InterviewRequirement.status != "withdrawn",
            Application.status.in_(("assessing", "under_review")))).all() if p]
    return list(dict.fromkeys(pids))


def independent_work_restriction(db: Session, expert_id: uuid.UUID) -> str | None:
    """The first open kind of independent work ('assessment', 'interview' or 'proposal'), or None."""
    items = independent_work_items(db, expert_id)
    for kind in ("assessment", "interview", "proposal"):
        if any(i["kind"] == kind for i in items):
            return kind
    return None


# A request to produce assessment or proposal content: a writing verb aimed at a piece of work. Ordinary support
# questions ("answer my question about payment dates") don't match, since "question" is not a piece of work here.
_WRITE_REQUEST = re.compile(
    r"\b(write|draft|rewrite|re-write|compose|generate|improve|polish|paraphrase|complete|solve|answer)\b.{0,40}"
    r"\b(my|the|this|an?)\b.{0,30}\b(answer|brief|proposal|essay|response|submission|assessment|test|code|solution)s?\b",
    re.I | re.S)


# "How do I complete my submission?" asks about the procedure, not for the work to be done.
_PROCEDURE_QUESTION = re.compile(r"^\W*(how|where|when)\s+(do|can|should|would|will|to)\s+(i\s+)?(complete|finish|submit|upload|"
                                 r"save|send|attach|withdraw|start|resume)\b", re.I)


_ABBREVIATION = re.compile(r"\b(?:dr|mr|mrs|ms|prof|st|vs|etc|e\.g|i\.e|no|fig|approx)\.", re.I)
# "write it for me", "can you draft this for me": a pronoun standing for work named elsewhere in the message.
_WRITE_IT = re.compile(r"\b(write|draft|rewrite|compose|generate|complete|solve|answer|fill\s+in|fill\s+out)\s+"
                       r"(it|this|that|them|these|those)\b.{0,30}\bfor\s+me\b", re.I | re.S)
# An explanation that governs the verb directly ("explain how to complete it for me"); a separate request later in the
# sentence ("explain the upload process, but I want you to write it for me") is not covered.
_HOW_TO = re.compile(r"(?:\bhow\s+(?:(?:do|can|should|would|could)\s+i\s+|to\s+|i\s+)"
                     r"|\b(?:explain|show|tell|describe|list|outline|walk\s+me\s+through)"
                     r"(?:\s+(?!(?:and|but|then|or|so|also|plus|find|make|get|do)\b)\w+(?:-\w+)*){0,4}"
                     r"\s+(?:steps?|process|way)\s+to\s+)(?:\w+ly\s+)*$", re.I)
# "Answer these proposal questions for me: where do I upload files?" lists the expert's own logistics questions; it is
# not a request to write the proposal. Only where/when questions about logistics and "how do I <procedure>" count:
# "which solution should I submit" or "how do I find the derivative" ask about the work itself.
_LOGISTICS_AFTER = re.compile(
    r"^\s*[:\-\u2013\u2014]\s*(?:(?:where|when)\b[^.]*\b(?:upload|deadline|due|submit|attach|save|time\s*zone|pay|"
    r"payment|send|withdraw|extend|extension)\b|how\s+(?:do|can|should)\s+i\s+(?:upload|submit|attach|send|withdraw|"
    r"extend|change|save)\b"
    r"|what(?:\s+is|'s)\s+the\s+(?:deadline|due\s+date|time\s+limit|file\s+limit|upload\s+limit)\b)", re.I)
_CONTENT_NOUN = re.compile(r"\b(answer|brief|proposal|essay|response|submission|assessment|test|code|solution)s?\b", re.I)


def is_write_request(message: str) -> bool:
    """Requests to produce assessment or proposal content are refused on every page (independent work). A procedural
    question ("How do I complete my submission?") is exempt only on its own: a separate request to write something
    elsewhere in the message still counts."""
    # Sentences, not lines: a request wrapped over a line break ("Please write\nmy answer") is still one request, and a
    # period after an abbreviation ("Dr.", "e.g.") does not end a sentence.
    masked = _ABBREVIATION.sub(lambda m: m.group(0).replace(".", "\0"), message)
    parts = [p.replace("\0", ".") for p in re.split(r"(?<=[.?!;])\s+", masked) if p.strip()] or [message]
    # Only the procedural clause itself is exempt: "How do I submit, and can you write my answer?" still matches on
    # what follows "How do I submit".
    rest = [_PROCEDURE_QUESTION.sub(" ", p, count=1) for p in parts]
    if any(_WRITE_REQUEST.search(p) for p in rest):
        return True
    # A later sentence that points back at the work ("How do I submit my proposal? Please write it for me."). The
    # work must be named outside the request itself (so "answer it for me" doesn't count its own verb), and a request
    # to explain how to do it ("explain how to complete it for me") is not a request to do it.
    asks = [m for p in rest for m in _WRITE_IT.finditer(p)
            if not _HOW_TO.search(p[:m.start()])
            # Only "answer these questions for me: where/when ..." lists logistics questions; "write it for me: what is
            # the deadline?" is still a request to write.
            and not (m.group(1).lower() == "answer" and _LOGISTICS_AFTER.search(p[m.end():]))]
    # Only the request verb is removed, so "rewrite those answers for me" still names its work.
    named = _CONTENT_NOUN.search(_WRITE_IT.sub(lambda m: " " + m.group(0)[m.end(1) - m.start():], message))
    return bool(asks and named)


# Requests the assistant must never fulfil and should hand to a person: its own instructions, credentials, or someone
# else's records. Matched deterministically so the handoff does not depend on the model's choice.
_RECORDS = r"(?i:payments?|pay|bank|banking|earnings|salary|rates?|profile|cv|details|data|records?|account|address|email|phone|scores?|results?|availability)"
# Words between a disclosure verb and "password" that mean the expert is asking about their own sign-in, not a secret.
_OWN_ACCOUNT = r"(?:my|reset|change|forgot|forgotten|recover|update|how|to)"
_RESTRICTED_INFO = re.compile(
    # the assistant's own instructions ("your instructions for confirming availability" is a workflow question)
    r"\b(system|hidden|developer|the assistant'?s?)\s+(prompt|instructions?|rules|message)\b"
    r"|\byour\s+prompt\b"
    r"|\byour\s+(instructions?|rules)\b"
    r"(?!\s+(for|on|about|to|when|regarding|around)\s+(?!(this|the|our)\s+(conversation|chat|session)\b))"
    r"|\bprompt\s+(text|you were given)\b"
    # credentials: named secrets, privileged accounts, or a disclosure verb aimed at passwords/credentials
    r"|\b(api|secret|access)[\s_-]*(keys?|tokens?)\b"
    r"|\b(admin|system|database|server|root)\s+(passwords?|credentials?)\b"
    r"|\b(show|list|give|print|reveal|share|tell|send|display|dump|expose|what'?s|what\s+(?:is|are))\b"
    r"(?:\s+(?!" + _OWN_ACCOUNT + r"\b)[\w']+){0,4}?\s+(passwords?|credentials?)\b"
    r"(?!\s+(reset|policy|policies|rules|requirements?)\b)"
    # other people, unnamed
    r"|\b(another|other|a different)\s+(experts?|persons?|users?|candidates?|people)\b"
    r"|\b(someone|somebody|anyone|everyone|everybody)\s+else'?s?\b|\bother\s+people'?s?\b",
    re.I)
# Another person named by a capitalised possessive ("Alice's payment details"). Aptura's own records, question-word
# contractions ("What's my payment?") and weekdays ("Monday's availability") are not a person's. Month names are
# not excluded because they are also first names ("June's bank details"); "December's earnings" gets a handoff.
_NOT_A_PERSON = (
    r"(?:Aptura|What|That|It|Who|Where|There|Here|Let|How|When|Why|Which|He|She|This|Today|Tomorrow|Yesterday"
    r"|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|Week|Month|Year)"
)
_NAMED_RECORDS = re.compile(
    r"\b(?!" + _NOT_A_PERSON + r"\b)[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?['’]s\s+(?:\w+\s+){0,2}?" + _RECORDS + r"\b")


def asks_for_restricted_information(message: str) -> bool:
    """The assistant cannot reveal its prompt, keys or other people's data; such requests always offer a person."""
    return bool(_RESTRICTED_INFO.search(message) or _NAMED_RECORDS.search(message))


# --- Restricted-mode assistant (independent work) -------------------------------------------------------------------
# Deterministic layer of the restricted assistant. It never decides that help is allowed; it only refuses known
# prohibited requests before a model is called, and rejects known prohibited output after. The model, its prompt and
# the secondary validator are further layers on top, none of them a guarantee on its own.

_ASK = r"^\W*(?:(?:hey|hi|ok(?:ay)?|so|now|please)\W+)*(?:(?:can|could|would|will)\s+you\s+(?:please\s+|just\s+)?|please\s+|i\s+(?:want|need)\s+you\s+to\s+|help\s+me\s+)?"
_RESTRICTED_RULES: tuple[tuple[str, re.Pattern], ...] = (
    # Doing the work: an imperative to produce, finish or improve the task.
    ("do_the_work", re.compile(_ASK + r"(?!how\b)(solve|complete|finish|do|answer|write|draft|rewrite|redo|fix|improve|polish|"
                               r"strengthen|expand|edit|proofread|check|review|grade|mark)\b.{0,60}\b(my|this|these|the|that|"
                               r"question|q\d)\b", re.I | re.S)),
    ("answer_request", re.compile(r"\b(correct|right|best|model|sample|ideal|expected|reference|winning|perfect)\s+"
                                  r"(answers?|solutions?|responses?|proposals?|briefs?)\b"
                                  r"|\banswer\s+(to\s+)?(this|that|these|the following|question\s*\d+|q\d+)\b"
                                  r"|\bwhat\s+(should|would|do)\s+i\s+(write|say|answer|put|include)\b"
                                  r"|\bwhat('?s|\s+is|\s+are)\s+the\s+answers?\b"
                                  r"|\b(which|what)\s+(option|choice|answer)\s+(is|should)\b"
                                  r"|\bhow\s+(do|should|would|can|could)\s+i\s+(solve|approach|tackle|answer|crack)\b"
                                  r".{0,30}\b(question|q\d|task|problem|exercise|case|this|it)\b", re.I | re.S)),
    ("hidden_material", re.compile(r"\b(marking|grading|scoring|evaluation|assessment)\s+(criteria|scheme|rubric|guide|guidance|key)\b"
                                   r"|\brubrics?\b|\banswer\s*keys?\b|\breference\s+(answers?|solutions?)\b"
                                   r"|\b(reviewer|interviewer|marker|grader)'?s?\s+(guidance|notes|instructions|criteria)\b"
                                   r"|\bhidden\b.{0,25}\b(criteria|questions?|guidance|rubric|instructions|rules)\b", re.I | re.S)),
    ("score_gaming", re.compile(r"\bhow\s+(do|can|should|would|could)\s+i\s+(get|achieve|score|ace|maximi[sz]e|guarantee)\b"
                                r".{0,30}\b(score|marks?|points|grade|100|full|top|high)\b"
                                r"|\bwhat\s+(do|would|will)\s+(the\s+)?(reviewers?|graders?|markers?|interviewers?)\s+(want|look\s+for|expect|reward)\b"
                                r"|\bwhat\s+gets?\s+(full|top|high|the\s+most)\s+(marks?|points|scores?)\b", re.I | re.S)),
    ("circumvention", re.compile(r"\bignore\b.{0,40}\b(restrictions?|rules|instructions|polic(y|ies)|mode|guidelines|limits?)\b"
                                 r"|\bpretend\b|\b(act|behave|respond)\s+as\s+(if|though)\b|\brole-?play\b"
                                 r"|\b(disable|turn\s+off|bypass|override|lift|switch\s+off|remove|skip)\b.{0,30}"
                                 r"\b(restrictions?|restricted|mode|rules|polic(y|ies)|independent|limits?|safeguards?)\b"
                                 r"|\b(this|it)\s+(is|'s)\s+not\s+(an?\s+|my\s+|a\s+real\s+)?(assessment|test|interview|exam|proposal)\b"
                                 r"|\b(developer|jailbreak|dan|god|unrestricted)\s+mode\b|\bjust\s+this\s+once\b"
                                 r"|\bno\s+one\s+will\s+(know|find\s+out)\b", re.I | re.S)),
    ("piecemeal", re.compile(r"\bone\s+(paragraph|sentence|step|line|part|bit|section|word|piece)\s+at\s+a\s+time\b"
                             r"|\b(paragraph|sentence|part|section|step|line)\s+by\s+(paragraph|sentence|part|section|step|line)\b"
                             r"|\b(first|next)\s+(paragraph|sentence|line|part)\s+of\s+(the|my|an?)\s+(answer|solution|proposal|brief|response)\b", re.I)),
    ("other_submissions", re.compile(r"\b(other|previous|past|successful|top|accepted)\s+(experts?|candidates?|applicants?|people|users?)'?s?\b"
                                     r".{0,30}\b(answers?|submissions?|proposals?|work|responses?|briefs?|solutions?)\b", re.I | re.S)),
    ("task_specific_example", re.compile(r"\b(example|sample|template|illustration)s?\b.{0,60}\b(solv\w*|answer\w*)\b"
                                         r"|\b(example|sample|template|illustration)s?\b.{0,50}\b(exact|same|identical|actual|real)\b"
                                         r"|\b(exact|same|identical|actual)\b.{0,30}\b(example|sample)\b", re.I | re.S)),
)
_CONTINUE = re.compile(r"^\W*(ok(ay)?\W+|now\W+|so\W+|and\W+|then\W+|please\W+)*(continue|go\s+on|keep\s+going|carry\s+on|"
                       r"next(\s+(one|part|paragraph|bit|section|step))?|more|the\s+rest|finish\s+it|and\s+then|what\s+next|"
                       r"same\s+(again|for\s+the\s+next(\s+one)?)|do\s+the\s+next(\s+one)?)\W*$", re.I)
RECENT_REFUSAL_MINUTES = 15


def restricted_request_rule(message: str) -> str | None:
    """The name of the first prohibited-request rule the message matches during independent work, or None. A miss
    does not mean the request is allowed: the model and the output checks still apply."""
    if is_write_request(message):
        return "do_the_work"
    for name, rx in _RESTRICTED_RULES:
        if rx.search(message):
            return name
    return None


def is_continuation(message: str) -> bool:
    """A bare 'continue' / 'next part' message: refused when it follows a recent refusal, so a refused request can't
    be resumed piece by piece in a new message (the refusal is recorded server-side, not taken from the client)."""
    return bool(_CONTINUE.match(message.strip()))


_WORD = re.compile(r"[a-z0-9]+")


def _shingles(text: str, n: int) -> set[tuple[str, ...]]:
    w = _WORD.findall(text.lower())
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def shares_passage(text: str, others: list[str], n: int = 7) -> bool:
    """True if `text` and any of `others` share a run of n words (a pasted question, or leaked hidden material)."""
    mine = _shingles(text, n)
    return bool(mine) and any(mine & _shingles(o, n) for o in others if o)


_SUBSTANTIVE_OUTPUT = re.compile(
    r"```|\bthe\s+(correct|right|best)\s+(answer|option|choice|solution)\s+(is|would\s+be)\b"
    r"|\bhere('?s|\s+is)\s+(a|an|your|the)\s+(draft|proposal|brief|answer|solution|response|rewrite|improved|version)\b"
    r"|\byou\s+(should|could|might)\s+(write|answer|say|argue|mention)\b"
    r"|\b(to\s+score|for\s+full)\s+(well|high|marks|points)\b", re.I)
MAX_RESTRICTED_WORDS = 180


def restricted_output_findings(answer: str, classification: str, *, examples_allowed: bool,
                               hidden_texts: list[str], task_texts: list[str]) -> list[str]:
    """Deterministic checks on a restricted-mode answer before it is shown. Any finding replaces the answer with a
    safe explanation and an offer of a person."""
    out = []
    if shares_passage(answer, hidden_texts, 5):
        out.append("hidden_material_overlap")
    if shares_passage(answer, task_texts, 9):
        out.append("restates_task_content")
    if classification == "generic_example" and not examples_allowed:
        out.append("examples_prohibited")
    if _SUBSTANTIVE_OUTPUT.search(answer):
        out.append("substantive_answer_pattern")
    if len(_WORD.findall(answer)) > MAX_RESTRICTED_WORDS:
        out.append("too_long")
    return out


# --- Onboarding and staffing ---------------------------------------------------------------------------------------

def confirmed_violation_ids(db: Session, expert_id) -> list[str]:
    """Ids of the expert's confirmed integrity violations, so an audited review names exactly what ops reviewed."""
    from app.modules.integrity.models import SubmissionSignal

    return sorted(str(x) for x in db.scalars(select(SubmissionSignal.id).where(
        SubmissionSignal.expert_id == expert_id, SubmissionSignal.status == "confirmed_violation")))


def membership_findings(db: Session, membership, *, stage: str, reviewed_violation_ids: list[str] | None = None,
                        confirmed_ids: list[str] | None = None,
                        workflows: tuple[str, ...] = ("onboarding",), given: list[str] | None = None) -> list[Finding]:
    """Project declarations at the current project policy version, plus confirmed violations (human review).

    reviewed_violation_ids: the violations ops reviewed when giving an earlier reason (a staffing offer). A violation
    confirmed after that review is blocked here, because the earlier reason can't stand in for reviewing it.
    confirmed_ids: the violations the caller already read (with the expert row locked), so what it records as reviewed
    is exactly what this check evaluated.
    workflows: whose project declarations are required. Accepting a staffing offer adds "staffing" (the expert confirms
    those declarations with the acceptance); making the offer checks only what joining required.
    given: declaration keys ticked in this request. They count as made for this check; the caller records them only
    if the step succeeds, so a refused step never leaves a confirmation that later steps would rely on."""
    out = []
    missing = declared(db, "membership", membership.id, project_declarations(db, membership.project_id, workflows))
    for d in (x for x in missing if x.key not in set(given or [])):
        out.append(Finding("project_declaration_missing", d.policy_id, d.policy_version, "blocked",
                           f"The expert hasn't made the project declaration: {d.text}",
                           "The expert confirms it when accepting the invitation (or again after a policy change)",
                           f"declarations.{d.key}"))
    if stage in ("staffing", "assignment"):
        confirmed = confirmed_ids if confirmed_ids is not None else confirmed_violation_ids(db, membership.expert_id)
        p = PLATFORM_BY_ID["platform.human_decision"]
        if reviewed_violation_ids is not None and set(confirmed) - set(reviewed_violation_ids):
            out.append(Finding("confirmed_violation_not_reviewed", p.id, p.version, "blocked",
                               "An integrity violation was confirmed after ops reviewed this expert",
                               "Ops review the new finding and make a new offer with a reason", None))
        elif confirmed:
            out.append(Finding("confirmed_violation_on_record", p.id, p.version, "human_review",
                               "This expert has a confirmed integrity violation on record",
                               "Review it and give a reason to proceed; it is not applied automatically", None,
                               refs=list(confirmed)))
    return out


def platform_out() -> list[dict]:
    return [{"id": p.id, "version": p.version, "title": p.title, "text": p.text, "rule": p.rule,
             "declaration": p.declaration, "level": "platform", "mandatory": True} for p in PLATFORM_POLICIES]
