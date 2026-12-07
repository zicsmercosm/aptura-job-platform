"""Demo data for PR #5 (connected experience). Fictional throughout; no real client data.

Additive and idempotent: it only adds structured job descriptions, an interview library, project onboarding resources
and proposal guidance (as a new form version), and records a marker so it runs once. A fresh seed runs it at the end;
an existing demo database gets it only with `python -m seed --connected` (it never resets or deletes anything)."""
import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.audit.models import AuditEvent

MARKER = "demo_seed_connected_v1"

JOB_KEYS = ("job_type", "project_id", "pool_id", "title", "summary", "description", "requirements", "skills", "domain",
            "pay_min", "pay_max", "pay_unit", "currency", "location", "weekly_hours", "visibility")

PROCESS = ["Apply with your profile (your CV pre-fills it)", "Complete the required steps listed on this page",
           "Ops review (usually within 3 working days)", "Offer, identity verification and MSA (done once for the platform)"]

DETAILS = {
    "Software Engineers: AI code evaluation": {
        "overview": "Join a pool of engineers who judge and improve code written by AI models. Work is task-based and remote; "
                    "you choose projects that fit your stack and hours.",
        "project_context": "Pool role: you're matched to projects (for example code review, test writing or tutoring datasets) "
                           "as they open. Each project has its own terms.",
        "responsibilities": ["Compare AI-written solutions and rank them with a written rationale",
                             "Find bugs, edge cases and security issues", "Write corrected reference solutions and tests"],
        "mandatory_qualifications": ["3+ years of professional Python", "Comfortable reading unfamiliar code quickly"],
        "preferred_qualifications": ["SQL or data engineering experience", "Code review experience in a team setting"],
        "commitment": "10 to 20 hours a week, flexible; tell us your weekly availability every Friday.",
        "compensation_note": "Advertised range; your rate is confirmed in your offer and in each project's terms.",
        "payment_schedule": "Weekly or monthly depending on the project; shown in each project's terms.",
        "process": PROCESS},
    "Physicians: medical AI evaluation": {
        "overview": "Licensed physicians review answers from a medical AI assistant for safety and accuracy, and write better answers.",
        "project_context": "Pool role for clinical evaluation projects. Work never involves real patient data.",
        "responsibilities": ["Grade AI answers for clinical safety and accuracy", "Flag unsafe advice and explain why",
                             "Write model answers that follow current guidelines"],
        "mandatory_qualifications": ["Full medical licence", "5+ years post-qualification"],
        "preferred_qualifications": ["Medical writing or guideline work", "Emergency or primary care experience"],
        "commitment": "5 to 10 hours a week.",
        "compensation_note": "Advertised range; your rate is confirmed in your offer.",
        "payment_schedule": "Monthly for clinical projects, with a cutoff on the 25th.",
        "process": PROCESS},
    "Finance experts: valuation and accounting": {
        "overview": "Analysts and accountants write and check financial reasoning tasks used to evaluate AI models.",
        "responsibilities": ["Write valuation and accounting questions with worked answers", "Check AI reasoning for errors"],
        "mandatory_qualifications": ["CFA, ACA or equivalent experience"],
        "preferred_qualifications": ["IFRS reporting experience", "Financial modelling in spreadsheets"],
        "commitment": "5 to 15 hours a week.",
        "compensation_note": "Advertised range; your rate is confirmed in your offer.",
        "process": PROCESS},
    "Lawyers: contract review": {
        "overview": "Qualified lawyers review AI-drafted contract clauses and explain what a careful lawyer would change.",
        "responsibilities": ["Review AI-drafted clauses for legal accuracy and risk", "Write short, reasoned corrections"],
        "mandatory_qualifications": ["Qualified lawyer (any common-law jurisdiction)", "Contract drafting experience"],
        "preferred_qualifications": ["Commercial or employment law practice"],
        "commitment": "5 to 10 hours a week.",
        "compensation_note": "Advertised range; your rate is confirmed in your offer.",
        "process": ["Apply with your profile", "Ops review of your profile (no test for this role)", PROCESS[-1]]},
    "Python Code Reviewer: Project Atlas": {
        "overview": "A short project reviewing Python solutions written by a code model for a fictional AI lab (Northwind AI).",
        "project_context": "Project Atlas: score solutions for correctness, efficiency and readability, then write a corrected reference.",
        "responsibilities": ["Score each solution 1 to 5 on three criteria", "Explain every score of 2 or less",
                             "Write a corrected reference solution"],
        "mandatory_qualifications": ["Python", "Code review experience"],
        "commitment": "About 15 hours a week for the project's duration.",
        "compensation_note": "Advertised range; the project rate is confirmed in your project terms.",
        "payment_schedule": "Weekly, for the previous Saturday-to-Friday week.",
        "process": PROCESS},
}

PY_INTERVIEW = {
    "name": "Python code review interview", "description": "A short written interview on reviewing AI-written Python.",
    "domain": "Software engineering", "competencies": ["Code review", "Python correctness", "Communication"],
    "visibility": "catalogue",
    "version": {
        "instructions": "Answer in your own words; no AI tools. About 25 minutes. You can save and come back until the timer ends.",
        "questions": [
            {"id": "q1", "prompt": "A function uses a mutable default argument. Explain the bug and how you would fix and test it.",
             "type": "technical", "competency": "Python correctness", "max_minutes": 6,
             "reviewer_guidance": "Strong: shared default across calls, None sentinel, a test calling twice."},
            {"id": "q2", "prompt": "How do you decide whether an AI-written solution needs a small fix or a rewrite?",
             "type": "open", "competency": "Code review", "max_minutes": 6,
             "reviewer_guidance": "Strong: correctness first, then clarity and complexity; names a threshold and gives an example."},
            {"id": "q3", "prompt": "Write the comment you would leave on a correct but hard-to-read solution.",
             "type": "scenario", "competency": "Communication", "required": False, "max_minutes": 5,
             "reviewer_guidance": "Specific, kind, actionable."}],
        "rubric": [{"criterion": "Finds the real defect", "competency": "Python correctness", "weight": 3},
                   {"criterion": "Sound review judgement", "competency": "Code review", "weight": 2},
                   {"criterion": "Clear written feedback", "competency": "Communication", "weight": 1}],
        "reviewer_guidance": "Pass when the defect is found and the review judgement is sound; style alone doesn't fail anyone.",
        "example_questions": ["How would you check that a sorting function is stable?"],
        "answer_formats": ["text"], "max_attempts": 2, "validity_days": 365, "duration_minutes": 25,
        "invitation_expiry_days": 7, "adaptive": True, "max_followups": 1}}

CLINICAL_INTERVIEW = {
    "name": "Clinical safety judgement interview", "description": "Invitation-only interview for clinical reviewers.",
    "domain": "Medicine", "competencies": ["Clinical safety", "Escalation judgement"], "visibility": "invitation",
    "version": {
        "instructions": "Answer as you would advise a colleague. About 20 minutes.",
        "questions": [
            {"id": "q1", "prompt": "An AI answer tells a patient with chest pain to rest and see a GP next week. What is wrong and what should it say?",
             "type": "scenario", "competency": "Clinical safety", "max_minutes": 8,
             "reviewer_guidance": "Strong: red-flag symptoms, emergency escalation, safety-netting."},
            {"id": "q2", "prompt": "When should an AI assistant refuse to give dosing advice?", "type": "open",
             "competency": "Escalation judgement", "max_minutes": 6}],
        "rubric": [{"criterion": "Identifies the safety risk", "competency": "Clinical safety", "weight": 3},
                   {"criterion": "Appropriate escalation", "competency": "Escalation judgement", "weight": 2}],
        "answer_formats": ["text"], "max_attempts": 1, "validity_days": 365, "duration_minutes": 20}}

# Experimental live AI interview (spoken, real time). Turned off unless LIVE_INTERVIEW_ENABLED is set; candidates can
# always take the same questions in the written timed format.
LIVE_INTERVIEW = {
    "name": "FP&A live conversation (experimental)",
    "description": "A short spoken interview with an AI interviewer on forecasting and variance analysis.",
    "domain": "Finance", "competencies": ["Forecasting", "Variance analysis", "Stakeholder communication"],
    "visibility": "catalogue",
    "version": {
        "format": "live", "max_questions": 3,
        "interviewer_instructions": "Ask for concrete examples from the candidate's own work.",
        "instructions": "Speak your answers. About 8 minutes. You can choose the written format instead.",
        "questions": [
            {"id": "q1", "prompt": "Walk me through how you would build a rolling twelve-month revenue forecast for a subscription business.",
             "type": "technical", "competency": "Forecasting", "max_minutes": 3,
             "reviewer_guidance": "Strong: drivers (new, churn, expansion), cohorts, assumptions reviewed monthly."},
            {"id": "q2", "prompt": "Operating costs came in ten percent over budget last quarter. How would you explain the variance?",
             "type": "scenario", "competency": "Variance analysis", "max_minutes": 3,
             "reviewer_guidance": "Strong: price versus volume versus timing, one-offs separated, owners named."},
            {"id": "q3", "prompt": "How would you tell a sales leader that their forecast is too optimistic?",
             "type": "open", "competency": "Stakeholder communication", "max_minutes": 2,
             "reviewer_guidance": "Evidence-led, respectful, proposes a joint review."}],
        "rubric": [{"criterion": "Sound forecasting method", "competency": "Forecasting", "weight": 2},
                   {"criterion": "Clear variance reasoning", "competency": "Variance analysis", "weight": 2},
                   {"criterion": "Constructive communication", "competency": "Stakeholder communication", "weight": 1}],
        "reviewer_guidance": "Score what was said, not how it was said: transcription errors and accents never count against anyone.",
        "example_questions": ["Which single driver would you watch most closely, and why?"],
        "answer_formats": ["text"], "max_attempts": 2, "validity_days": 365, "duration_minutes": 8,
        "invitation_expiry_days": 7, "adaptive": True, "max_followups": 1}}

GUIDANCE = {
    "purpose": "Propose one legal reasoning brief that an AI model will be evaluated on. Good briefs test judgement, not recall.",
    "deliverables": ["A brief outline (up to 400 words)", "Optional: a one-page PDF with supporting notes"],
    "submission_requirements": ["Your own work, written without AI assistance (project policy)",
                                "No real client names, cases you worked on, or confidential material",
                                "Pick one area of law and one role"],
    "examples": [{"title": "What a strong outline covers (generic)",
                  "body": "States the legal question, the facts that matter, the rule a careful lawyer would apply, the "
                          "points where reasonable lawyers might disagree, and what a complete answer must include."}],
    "permitted_tools": "Legal databases and your own notes. No AI writing tools.",
}


def _done() -> bool:
    with SessionLocal() as db:
        return db.scalar(select(AuditEvent.id).where(AuditEvent.action == MARKER).limit(1)) is not None


def _mark(actor_id: str) -> None:
    with SessionLocal() as db:
        db.add(AuditEvent(actor_id=actor_id, entity_type="system", entity_id=actor_id, action=MARKER, meta={}))
        db.commit()


FORM_DRAFT = "demo_seed_connected_form_draft"


FORM_INTENT = "demo_seed_connected_form_intent"


def _intend_form_version(project_id: str, from_version: int) -> None:
    """Recorded before asking the API for a new form version: if the run stops after the API commits the draft but
    before the draft is recorded, the next run can still recognise it (see _owns_draft)."""
    with SessionLocal() as db:
        db.add(AuditEvent(entity_type="project", entity_id=uuid.UUID(project_id), action=FORM_INTENT,
                          meta={"from_version": from_version}))
        db.commit()


def _owns_draft(draft: dict, project_id: str, seed_user_id: str) -> bool:
    """A draft is this seed's own if it was recorded, or if it is the version right after one the seed said it would
    copy and the seed's ops user created it. Drafts by anyone else are never touched."""
    from app.modules.proposals.models import ProposalForm

    with SessionLocal() as db:
        if db.scalar(select(AuditEvent.id).where(AuditEvent.action == FORM_DRAFT,
                                                 AuditEvent.entity_id == uuid.UUID(draft["id"])).limit(1)):
            return True
        intents = {(e.meta or {}).get("from_version") for e in db.scalars(select(AuditEvent).where(
            AuditEvent.action == FORM_INTENT, AuditEvent.entity_id == uuid.UUID(project_id)))}
        form = db.get(ProposalForm, uuid.UUID(draft["id"]))
        return (form is not None and str(form.created_by) == seed_user_id and draft["version"] - 1 in intents)


def _record_form_draft(form_id: str) -> None:
    with SessionLocal() as db:
        db.add(AuditEvent(entity_type="proposal_form", entity_id=uuid.UUID(form_id), action=FORM_DRAFT, meta={}))
        db.commit()


def _job_body(j: dict, **extra) -> dict:
    return {k: j[k] for k in JOB_KEYS if k in j} | {"assessment_version_ids": [s["version_id"] for s in j["steps"]]} | extra


def _ensure_interview(ops, lib: dict, body: dict) -> str | None:
    """Reuse an existing definition (publishing its draft if an earlier run stopped half-way) or create it. Returns
    the latest published version id."""
    d = lib.get(body["name"]) or ops.post("/ops/interview-library", body)
    published = [v for v in d["versions"] if v["status"] == "published"]
    if published:
        return max(published, key=lambda v: v["version"])["id"]
    draft = max((v for v in d["versions"] if v["status"] == "draft"), key=lambda v: v["version"], default=None)
    return ops.post(f"/ops/interview-versions/{draft['id']}/publish", {})["id"] if draft else None


def connected_demo(ops) -> None:
    if _done():
        # Additions made after the first connected seed still install on databases that already have it.
        lib = {d["name"]: d for d in ops.get("/ops/interview-library")}
        if LIVE_INTERVIEW["name"] not in lib:
            print("Adding the experimental live AI interview to the library…")
            _ensure_interview(ops, lib, LIVE_INTERVIEW)  # created by this run, so its draft is ours to publish
        elif not any(v["status"] == "published" for v in lib[LIVE_INTERVIEW["name"]]["versions"]):
            # Someone's unpublished interview with this name: never publish another person's draft.
            print(f"Skipped the live AI interview: an unpublished '{LIVE_INTERVIEW['name']}' already exists. "
                  "Publish or rename it in the interview library.")
        print("Connected-experience demo data already present.")
        return
    print("Seeding connected-experience data (job descriptions, interview library, onboarding resources, proposal guidance)…")
    jobs = {j["title"]: j for j in ops.get("/ops/jobs")}
    for title, details in DETAILS.items():
        j = jobs.get(title)
        if j and not j.get("details"):
            ops.put(f"/ops/jobs/{j['id']}", _job_body(j, details=details | {"ai_assisted": False, "human_reviewed": True}))

    # Resumable: an existing definition is reused, and its draft is published if an earlier run stopped half-way.
    lib = {d["name"]: d for d in ops.get("/ops/interview-library")}
    versions = {}
    for body in (PY_INTERVIEW, CLINICAL_INTERVIEW, LIVE_INTERVIEW):
        vid = _ensure_interview(ops, lib, body)
        if vid:
            versions[body["name"]] = vid
    ext = jobs.get("Senior reviewers: Atlas extension")
    py_version = versions.get(PY_INTERVIEW["name"])
    if ext and py_version and py_version not in {s["version_id"] for s in ext.get("interview_steps", [])}:
        # The library transition adds the interview and keeps the job's other interview requirements; it is also the
        # only allowed route once people have applied.
        ops.post(f"/ops/interview-versions/{py_version}/transition",
                 {"job_ids": [ext["id"]], "reason": "Demo data: Atlas extension reviewers take the Python interview."})

    projects = {p["name"]: p for p in ops.get("/ops/projects")}
    atlas = projects.get("Atlas: AI code evaluation")
    if atlas:
        have = {r["title"] for r in ops.get(f"/ops/projects/{atlas['id']}/hub")}
        for kind, title, body, audience in [
            ("example", "Worked example: scoring a solution", "A generic solution scored 3/2/4 with the reasoning for each score. "
             "Use it to calibrate; real tasks differ.", "invitees"),
            ("training", "Atlas calibration training", "Score the five calibration tasks in the workspace before your first batch. "
             "Your lead reviews them with you.", "team")]:
            if title not in have:
                ops.post(f"/ops/projects/{atlas['id']}/hub", {"kind": kind, "title": title, "body": body, "audience": audience})

    me = ops.get("/auth/me")
    deferred = False
    lexicon = projects.get("Lexicon legal briefs")
    if lexicon:
        forms = ops.get(f"/ops/projects/{lexicon['id']}/proposal-forms")
        latest = max(forms, key=lambda f: f["version"]) if forms else None
        if latest and latest["status"] == "draft":
            if _owns_draft(latest, lexicon["id"], me["id"]):
                nv = latest  # this seed created the version in an earlier run that stopped before publishing: resume it
                _record_form_draft(nv["id"])
            else:
                nv = None  # someone else's draft: leave it alone, and leave the run unfinished so a rerun retries
                deferred = True
                print(f"Lexicon has an unpublished proposal form draft (version {latest['version']}) that this seed did "
                      "not create; skipping proposal guidance. Publish or discard that draft, then rerun.")
        elif latest and not (latest.get("guidance") or {}).get("purpose"):
            _intend_form_version(lexicon["id"], latest["version"])
            nv = ops.post(f"/ops/proposal-forms/{latest['id']}/versions", {})
            _record_form_draft(nv["id"])
        else:
            nv = None
        if nv is not None:
            if not (nv.get("guidance") or {}).get("purpose"):
                body = {k: nv[k] for k in ("title", "instructions", "sections", "roles", "categories", "max_open_per_expert", "policy") if k in nv}
                if not any(f["id"] == "notes_file" for sec in body["sections"] for f in sec["fields"]):
                    body["sections"][-1]["fields"].append({"id": "notes_file", "type": "file", "label": "Supporting notes (optional PDF)",
                                                           "allowed_types": ["pdf"]})
                ops.put(f"/ops/proposal-forms/{nv['id']}", body | {"guidance": GUIDANCE})
            ops.post(f"/ops/proposal-forms/{nv['id']}/publish", {})
    if deferred:
        print("Connected-experience demo data is incomplete (see above); it was not marked as done.")
        return
    _mark(me["id"])
