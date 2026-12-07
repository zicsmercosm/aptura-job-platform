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
RULE_KEYS = set(PROTECTED_RULES) | {"ai_written_briefs_prohibited"}
RULE_LABELS = {"independent_work": "Independent work", "confidentiality": "Confidentiality",
               "sensitive_data_check": "Sensitive-data check", "human_decision": "Human decisions",
               "ai_written_briefs_prohibited": "AI-written briefs prohibited"}
PLATFORM_RULES = {k: True for k in PROTECTED_RULES} | {"ai_written_briefs_prohibited": False}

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


# --- Required declarations -------------------------------------------------------------------------------------------

def current_project_policy(db: Session, project_id: uuid.UUID | None):
    from app.modules.compliance.models import ProjectPolicy

    if project_id is None:
        return None
    return db.scalar(select(ProjectPolicy).where(ProjectPolicy.project_id == project_id)
                     .order_by(ProjectPolicy.version.desc()).limit(1))


def _platform_declarations() -> list[Declaration]:
    return [Declaration(p.rule, p.id, p.version, p.declaration) for p in PLATFORM_POLICIES if p.declaration]


def _extra(policy_id: str, version: str, items: list[dict] | None) -> list[Declaration]:
    return [Declaration(str(d["id"]), policy_id, version, str(d["text"])) for d in (items or []) if d.get("id") and d.get("text")]


def project_declarations(db: Session, project_id: uuid.UUID) -> list[Declaration]:
    """What an expert declares when joining a project (onboarding): confidentiality plus the project's own."""
    pp = current_project_policy(db, project_id)
    conf = PLATFORM_BY_ID["platform.confidentiality"]
    out = [Declaration(conf.rule, conf.id, conf.version, conf.declaration)]
    if pp:
        out += _extra(f"project:{project_id}", str(pp.version), pp.declarations)
    return out


def assessment_declarations(db: Session, version, project_ids: list[uuid.UUID] | None = None) -> list[Declaration]:
    """Declarations for an assessment version, plus those of every project that uses it for this expert: the strictest
    combination applies, so the order in which memberships were created can never drop a project's rule."""
    policy = version.policy or {}
    pid, pver = f"assessment:{version.id}", str(version.version)
    out = _platform_declarations()
    if policy.get("permitted_tools"):
        out.append(Declaration("permitted_tools", pid, pver,
                               "I followed the permitted-tools rules for this assessment: " + str(policy["permitted_tools"])[:300]))
    pps = [pp for pp in (current_project_policy(db, x) for x in dict.fromkeys(project_ids or [])) if pp]
    if any(effective_rules(pp.rules, policy.get("rules")).get("ai_written_briefs_prohibited") for pp in pps) or \
            effective_rules(None, policy.get("rules")).get("ai_written_briefs_prohibited"):
        out.append(Declaration("no_ai_written_brief", pid, pver, NO_AI_BRIEF))
    for pp in pps:
        out += _extra(f"project:{pp.project_id}", str(pp.version), pp.declarations)
    out += _extra(pid, pver, policy.get("declarations"))
    return out


def proposal_declarations(db: Session, form) -> list[Declaration]:
    pp = current_project_policy(db, form.project_id)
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

def independent_work_restriction(db: Session, expert_id: uuid.UUID) -> str | None:
    """Server-side, from the database, so it holds across pages, tabs and sessions: 'assessment' while any attempt is
    in progress (independent work is platform-mandatory; a late attempt can still be submitted, so it counts), and
    'proposal' while the expert has a draft proposal for a project or form that prohibits AI-written briefs."""
    from app.modules.assessments.models import AssessmentAttempt
    from app.modules.proposals.models import Proposal

    if db.scalar(select(AssessmentAttempt.id).where(AssessmentAttempt.expert_id == expert_id,
                                                    AssessmentAttempt.status == "in_progress").limit(1)):
        return "assessment"
    for p in db.scalars(select(Proposal).where(Proposal.expert_id == expert_id, Proposal.status == "draft")).all():
        pp = current_project_policy(db, p.project_id)
        if effective_rules(pp.rules if pp else None, (p.form.policy or {}).get("rules")).get("ai_written_briefs_prohibited"):
            return "proposal"
    return None


# A request to produce assessment or proposal content: a writing verb aimed at a piece of work. Ordinary support
# questions ("answer my question about payment dates") don't match, since "question" is not a piece of work here.
_WRITE_REQUEST = re.compile(
    r"\b(write|draft|rewrite|re-write|compose|generate|improve|polish|paraphrase|complete|solve|answer)\b.{0,40}"
    r"\b(my|the|this|an?)\b.{0,30}\b(answer|brief|proposal|essay|response|submission|assessment|test|code|solution)s?\b",
    re.I | re.S)


def is_write_request(message: str) -> bool:
    """Requests to produce assessment or proposal content are refused on every page (independent work)."""
    return bool(_WRITE_REQUEST.search(message))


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


# --- Onboarding and staffing ---------------------------------------------------------------------------------------

def confirmed_violation_ids(db: Session, expert_id) -> list[str]:
    """Ids of the expert's confirmed integrity violations, so an audited review names exactly what ops reviewed."""
    from app.modules.integrity.models import SubmissionSignal

    return sorted(str(x) for x in db.scalars(select(SubmissionSignal.id).where(
        SubmissionSignal.expert_id == expert_id, SubmissionSignal.status == "confirmed_violation")))


def membership_findings(db: Session, membership, *, stage: str, reviewed_violation_ids: list[str] | None = None,
                        confirmed_ids: list[str] | None = None) -> list[Finding]:
    """Project declarations at the current project policy version, plus confirmed violations (human review).

    reviewed_violation_ids: the violations ops reviewed when giving an earlier reason (a staffing offer). A violation
    confirmed after that review is blocked here, because the earlier reason can't stand in for reviewing it.
    confirmed_ids: the violations the caller already read (with the expert row locked), so what it records as reviewed
    is exactly what this check evaluated."""
    out = []
    missing = declared(db, "membership", membership.id, project_declarations(db, membership.project_id))
    for d in missing:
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
