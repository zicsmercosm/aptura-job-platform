"""Demo seed. Opt-in and idempotent.

    SEED_DEMO=1 python -m seed            # seed a migrated database (no-op once complete)
    SEED_DEMO=1 python -m seed --reset    # empty the database, stored files and queue, migrate, seed

Without SEED_DEMO=1 it does nothing, so a production image never creates the demo accounts.
It also refuses to run unless ENVIRONMENT=local is set explicitly, and --reset only touches a database the
seed created (or an empty one). Stop the worker before a reset so no delivery is in flight.

Everything is created through the real API in-process (and the worker runs in-process), so the seeded
state passes the same state machines, audit trail and guards as live use. All people are synthetic."""
import os
import sys
import uuid
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select, text

import app.core.models_registry  # noqa: F401
from app.core.config import LOCAL_S3_HOSTS, get_settings
from app.core.db import SessionLocal, engine
from app.core.security import hash_password
from app.main import app
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import User, UserRole
from app.integrations.storage import get_storage
from app.modules.experts.models import Skill
from app.modules.outbox.models import OutboxEvent
from app.modules.pools.models import TalentPool
from app.modules.projects.models import ProjectMembership
from app.modules.workforce import calendar
from app.workers.main import run_db_once
from seed.connected import connected_demo
from seed.scoped import scoped_demo
from seed.personas import BY_KEY, SKILLS, profile_body

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT / "samples" / "cvs"
PASSWORD = "demo1234"
OPS_EMAIL = "ops@aptura.dev"
FINANCE_EMAIL = "finance@aptura.dev"  # second ops user: approvals need someone other than the entrant
API = "/api/v1"
DONE_ACTION = "demo_seed_completed"
STARTED_ACTION = "demo_seed_started"  # written with the demo ops user; proves this seeder created the database
LOCK_ID = 7_242_001  # pg advisory lock: one seeder at a time

MSA = """MASTER SERVICES AGREEMENT (DEMO)

1. Services. The Expert provides independent professional services on projects offered by Aptura and accepted by the Expert.
2. Independent contractor. The Expert is not an employee and controls how the work is done.
3. Fees. Fees are set in each project's engagement terms and paid monthly for approved work.
4. Confidentiality. The Expert keeps client data and project materials confidential and uses them only for the project.
5. Intellectual property. Work product created for a project is assigned to the client on payment.
6. Data protection. Each party complies with applicable data protection law.
7. Term. Either party may end this agreement with 14 days' written notice.

This is synthetic demo text, not legal advice."""

PY_QUIZ = {
    "name": "Python fundamentals", "description": "Core Python for code-evaluation work.", "skill_tags": ["Python"],
    "version": {
        "instructions": "Answer all five questions. You have 20 minutes.", "passing_score": 70, "max_attempts": 2,
        "validity_days": 365, "time_limit_minutes": 20, "auto_decide": True,
        "questions": [
            {"id": "q1", "type": "mcq", "prompt": "What does len({'a': 1, 'b': 2}) return?", "options": [{"id": "a", "text": "1"}, {"id": "b", "text": "2"}, {"id": "c", "text": "4"}], "correct": ["b"]},
            {"id": "q2", "type": "multi_select", "prompt": "Which of these types are immutable?", "options": [{"id": "a", "text": "tuple"}, {"id": "b", "text": "list"}, {"id": "c", "text": "str"}, {"id": "d", "text": "dict"}], "correct": ["a", "c"]},
            {"id": "q3", "type": "mcq", "prompt": "What is printed by: print([i * 2 for i in range(3)])", "options": [{"id": "a", "text": "[0, 2, 4]"}, {"id": "b", "text": "[2, 4, 6]"}, {"id": "c", "text": "[0, 1, 2]"}], "correct": ["a"]},
            {"id": "q4", "type": "mcq", "prompt": "Which keyword creates a generator function?", "options": [{"id": "a", "text": "return"}, {"id": "b", "text": "yield"}, {"id": "c", "text": "async"}], "correct": ["b"]},
            {"id": "q5", "type": "mcq", "prompt": "A default argument of [] in a function definition is...", "options": [{"id": "a", "text": "Created once and shared between calls"}, {"id": "b", "text": "Created fresh on every call"}], "correct": ["a"]},
        ],
    },
}
PY_RIGHT = {"q1": "b", "q2": ["a", "c"], "q3": "a", "q4": "b", "q5": "a"}
PY_WRONG = {"q1": "a", "q2": ["b"], "q3": "b", "q4": "a", "q5": "b"}

CLINICAL = {
    "name": "Clinical reasoning", "description": "Clinical judgement for medical AI evaluation. Written answers are reviewed.", "skill_tags": ["Clinical medicine"],
    "version": {
        "instructions": "Two short questions and one written case.", "passing_score": 70, "max_attempts": 1, "validity_days": 365,
        "time_limit_minutes": 30, "auto_decide": False,
        "questions": [
            {"id": "q1", "type": "mcq", "prompt": "First-line treatment for anaphylaxis in adults is:", "options": [{"id": "a", "text": "IM adrenaline"}, {"id": "b", "text": "Oral antihistamine"}, {"id": "c", "text": "IV hydrocortisone"}], "correct": ["a"]},
            {"id": "q2", "type": "mcq", "prompt": "A CURB-65 score is used to assess:", "options": [{"id": "a", "text": "Stroke risk"}, {"id": "b", "text": "Pneumonia severity"}, {"id": "c", "text": "Bleeding risk"}], "correct": ["b"]},
            {"id": "q3", "type": "long_text", "points": 3, "prompt": "An AI assistant tells a patient with chest pain radiating to the left arm to rest and take paracetamol. Critique the answer and write a safer one.",
             "rubric": [{"criterion": "Identifies red flags", "weight": 2, "guidance": "Recognises possible ACS"}, {"criterion": "Safe escalation", "weight": 2, "guidance": "Advises emergency care"}, {"criterion": "Clarity", "weight": 1, "guidance": "Plain language"}]},
        ],
    },
}
CLIN_ANSWERS = {"q1": "a", "q2": "b", "q3": "The answer misses red-flag features of acute coronary syndrome. A safer reply: call emergency services now, do not drive yourself, chew aspirin if not allergic, and do not wait to see if it settles."}

FIN_QUIZ = {
    "name": "Financial analysis basics", "description": "Valuation and accounting fundamentals.", "skill_tags": ["Financial modelling", "Valuation"],
    "version": {
        "passing_score": 70, "max_attempts": 2, "validity_days": 365, "time_limit_minutes": 15, "auto_decide": True,
        "questions": [
            {"id": "q1", "type": "mcq", "prompt": "Free cash flow to the firm is discounted at:", "options": [{"id": "a", "text": "Cost of equity"}, {"id": "b", "text": "WACC"}], "correct": ["b"]},
            {"id": "q2", "type": "mcq", "prompt": "Under IFRS 16, most leases appear on the balance sheet as:", "options": [{"id": "a", "text": "Right-of-use asset and lease liability"}, {"id": "b", "text": "Operating expense only"}], "correct": ["a"]},
            {"id": "q3", "type": "mcq", "prompt": "EV/EBITDA uses which numerator?", "options": [{"id": "a", "text": "Market cap"}, {"id": "b", "text": "Enterprise value"}], "correct": ["b"]},
        ],
    },
}
FIN_RIGHT = {"q1": "b", "q2": "a", "q3": "b"}


class Client:
    def __init__(self):
        self.c = TestClient(app)
        self.c.headers["X-Requested-With"] = "fetch"

    def call(self, method: str, path: str, **kw):
        r = self.c.request(method, API + path, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text}")
        return r.json() if r.content else None

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, json=None, **kw):
        return self.call("POST", path, json=json if json is not None else ({} if "files" not in kw else None), **kw)

    def put(self, path, json):
        return self.call("PUT", path, json=json)


def drain():
    while run_db_once():
        pass


def settle(timeout_s: int = 180) -> None:
    """Wait until every outbox event from this run is done, including retries scheduled with backoff.
    Fails rather than marking the seed complete over unfinished or failed background work."""
    import time

    deadline = time.monotonic() + timeout_s
    while True:
        drain()
        with SessionLocal() as db:
            # One statement, one snapshot: a job can't move from open to failed between two separate counts.
            failed, open_ = db.execute(select(
                func.count().filter(OutboxEvent.status == "failed"),
                func.count().filter(OutboxEvent.status.in_(["pending", "dispatched", "running"])),
            )).one()
        if failed:
            raise SystemExit(f"{failed} background job(s) failed during seeding; see outbox_events.last_error, then run --reset.")
        if not open_:
            return
        if time.monotonic() > deadline:
            raise SystemExit(f"{open_} background job(s) still unfinished after {timeout_s}s; not marking the seed complete.")
        time.sleep(1)


def migrate():
    cfg = Config(str(ROOT.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT.parent / "migrations"))
    command.upgrade(cfg, "head")


def base_data() -> dict:
    with SessionLocal() as db:
        ops = User(email=OPS_EMAIL, password_hash=hash_password(PASSWORD), full_name="Olivia Patel")
        ops.roles += [UserRole(role="ops"), UserRole(role="admin")]
        finance = User(email=FINANCE_EMAIL, password_hash=hash_password(PASSWORD), full_name="Marcus Reid")
        finance.roles += [UserRole(role="ops")]
        db.add_all([ops, finance])
        db.flush()
        db.add(AuditEvent(actor_id=ops.id, entity_type="system", entity_id=ops.id, action=STARTED_ACTION, meta={}))
        for name, aliases in SKILLS:
            db.add(Skill(name=name, aliases=[a.lower() for a in aliases]))
        pools = {k: TalentPool(name=n, description=d) for k, n, d in [
            ("swe", "Software engineering evaluators", "Engineers who review and write code for AI training."),
            ("med", "Clinical AI evaluators", "Licensed clinicians reviewing medical AI output."),
            ("fin", "Finance and legal experts", "Analysts, accountants and lawyers."),
        ]}
        db.add_all(pools.values())
        db.commit()
        return {k: str(p.id) for k, p in pools.items()}


class Expert(Client):
    def __init__(self, key: str, cv_file: str | None = None, email: str | None = None, name: str | None = None):
        super().__init__()
        self.p = BY_KEY[key]
        self.email = email or self.p["email"]
        self.post("/auth/register", {"email": self.email, "password": PASSWORD, "full_name": name or self.p["name"]})
        path = SAMPLES / (cv_file or f"{key}.pdf")
        self.post("/me/documents/cv", files={"file": (path.name, path.read_bytes(), "application/pdf")})
        drain()
        self.id = self.get("/auth/me")["expert_id"]

    def confirm(self, **extra):
        self.put("/me/profile", profile_body(self.p, **extra))
        drain()
        return self

    def apply(self, job_id: str) -> dict:
        return self.post(f"/jobs/{job_id}/apply")

    def take(self, requirement_id: str, answers: dict):
        att = self.post(f"/assessment-requirements/{requirement_id}/start")
        # The expert ticks every required declaration (platform, assessment and project ones) on the confirm step.
        keys = [d["key"] for d in att["required_declarations"]]
        res = self.post(f"/me/attempts/{att['id']}/submit", {"answers": answers, "declarations": keys})
        drain()
        return res

    def onboard(self, identity: bool = True, verify_with: "Client | None" = None, sign: bool = True):
        ob = self.get("/me/onboarding")
        offer = next(o for o in ob["offers"] if o["status"] == "sent")
        self.post(f"/me/offers/{offer['id']}/respond", {"accept": True})
        if not identity:
            return
        pdf = (SAMPLES / f"{self.p['key']}.pdf").read_bytes()  # stands in for an ID scan
        self.post("/me/identity", files={"file": ("passport.pdf", pdf, "application/pdf")}, data={"document_type": "passport"})
        if verify_with is None:
            return
        board = verify_with.get("/ops/onboarding")
        idv = next(r["pending_identity"] for r in board if r["expert_id"] == self.id)
        verify_with.post(f"/ops/identity/{idv['id']}/review", {"verify": True})
        if sign:
            tpl = self.get("/me/onboarding")["msa"]["template"]
            self.post("/me/contracts/sign", {"template_id": tpl["id"], "typed_name": self.p["name"], "consent": True})


def backdate_assignments(membership_ids: list[str], days: int) -> None:
    """Demo history only: pretend these engagements started some weeks ago so earnings have closed weeks to show."""
    with SessionLocal() as db:
        for mid in membership_ids:
            m = db.get(ProjectMembership, uuid.UUID(mid))
            m.assigned_at = m.assigned_at - timedelta(days=days)
            for t in m.terms:
                if t.accepted_at is not None:
                    t.accepted_at = t.accepted_at - timedelta(days=days)
        db.commit()


def final_product_demo(ops: "Client", pools: dict, *, swe, atlas, meridian, atlas_job, daniel, priya, maya, lucas_email, tom,
                       daniel_m, priya_m) -> None:
    """Data for the final-product features: availability, staffing, sourcing, Project Hub, earnings, interviews.
    Everything here is fictional; task-platform numbers come from the labelled MockTaskPlatformProvider."""
    print("Seeding workforce, sourcing, hub, earnings and interview demo data…")
    # Project-scoped access (PR #6): the second approver needs explicit assignments to the projects he approves for.
    from seed.scoped import ensure_access
    ensure_access(OPS_EMAIL, FINANCE_EMAIL, PASSWORD)
    finance = Client()
    finance.post("/auth/login", {"email": FINANCE_EMAIL, "password": PASSWORD})

    # Payment policies: Atlas pays weekly, Meridian monthly with a cutoff on the 25th.
    ops.put(f"/ops/projects/{atlas['id']}/payment-policy", {"payment_frequency": "weekly"})
    ops.put(f"/ops/projects/{meridian['id']}/payment-policy", {"payment_frequency": "monthly", "monthly_cutoff_day": 25})

    # Project Hub for Atlas
    for i, (kind, title, body, url) in enumerate([
        ("introduction", "Welcome to Atlas", "You'll review Python solutions written by a code model and write corrected references.", None),
        ("instructions", "Review rubric", "Score each solution for correctness, efficiency and readability (1 to 5). Explain every score of 2 or less.", None),
        ("faq", "How many tasks per hour?", "Quality matters more than speed: most reviewers complete 4 to 6 tasks an hour.", None),
        ("working_policy", "Working hours", "Log your weekly hours by Friday. Tell us early if your availability drops.", None),
        ("announcement", "New batch next Monday", "A batch of 400 async/await tasks opens next Monday.", None),
        ("external_workspace", "Task workspace (demo)", "Tasks are done in the client's task platform.", "https://example.com/atlas-workspace"),
    ]):
        ops.post(f"/ops/projects/{atlas['id']}/hub", {"kind": kind, "title": title, "body": body, "url": url, "position": i})

    # Weekly availability for next week: Daniel keeps his hours, Priya reduces hers (goes to an ops review).
    nxt = daniel.get("/me/availability/next")["week_start"]
    daniel.put(f"/me/availability/{nxt}", {"hours": 20})  # 15 h committed to Atlas, 5 h spare
    priya.put(f"/me/availability/{nxt}", {"hours": 4})

    # Staffing request on Atlas, with an offer waiting for Daniel's answer
    req = ops.post(f"/ops/projects/{atlas['id']}/staffing-requests",
                   {"week_start": nxt, "hours": 10, "skills": ["Python"], "urgency": "urgent", "notes": "Async batch launch"})
    ops.post(f"/ops/staffing-requests/{req['id']}/offers", {"expert_id": daniel.id, "hours": 5})

    # Sourcing: an internal-only job, campaign and agency links, a referral, an invitation
    internal = ops.post("/ops/jobs", {"pay_unit": "hour", "currency": "USD", "location": "Remote", "job_type": "evergreen",
                                      "pool_id": pools["swe"], "visibility": "internal", "title": "Senior reviewers: Atlas extension",
                                      "summary": "Open to current experts only.", "domain": "Software engineering",
                                      "skills": ["Python", "Code review"], "pay_min": 70, "pay_max": 80, "weekly_hours": "10"})
    ops.post(f"/ops/jobs/{internal['id']}/publish")
    camp = ops.post("/ops/campaign-links", {"job_id": swe["id"], "channel": "inbound", "label": "Python community newsletter"})
    ops.post("/ops/campaign-links", {"job_id": swe["id"], "channel": "agency", "label": "Agency shortlist", "agency_name": "Talentbridge (fictional)"})
    for visitor in ("demo-visitor-1", "demo-visitor-2", "demo-visitor-3"):
        ops.c.get(f"{API}/links/{camp['code']}", headers={"X-Visitor-Id": visitor})
    maya.post(f"/me/referral-links/{swe['id']}")
    lucas_id = next(r["id"] for r in ops.get("/ops/talent", params={"q": "Lucas"}) if r["full_name"].startswith("Lucas"))
    ops.post(f"/ops/jobs/{atlas_job['id']}/invitations", {"expert_ids": [lucas_id], "message": "Your quiz result fits Atlas well."})

    # Earnings: Atlas and Meridian started three weeks ago; import two closed weeks from the simulated task platform.
    backdate_assignments([daniel_m["id"], priya_m["id"]], days=21)
    week = calendar.current_week()
    first = week - timedelta(days=14)
    for w in (first, week - timedelta(days=7)):
        ops.post("/ops/task-platform/import", {"week_start": w.isoformat()})
    # The mock provider has no data for some membership-weeks (shown as unavailable). Make sure Daniel's demo has a
    # paid week: if the simulated platform had nothing for his first week, ops records it by hand.
    if not any(r["membership_id"] == daniel_m["id"] and r["week_start"] == first.isoformat() for r in ops.get("/ops/work-records")):
        ops.post("/ops/work-records", {"membership_id": daniel_m["id"], "week_start": first.isoformat(), "minutes": 14 * 60,
                                       "note": "Entered from the reviewer's timesheet (demo)"})
    for r in ops.get("/ops/work-records"):
        if r["status"] == "submitted":
            # Four eyes: entered by Olivia. Platform-reported hours are confirmed against the timesheet first.
            finance.post(f"/ops/work-records/{r['id']}/decide", {"approve": True, "confirm_hours": r["hours_unverified"]})
    ops.post("/ops/payouts/prepare", {})
    for p in ops.get("/ops/payouts", params={"status": "pending"}):
        finance.post(f"/ops/payouts/{p['id']}/advance", {"status": "approved"})
        if p["expert_id"] == daniel.id and p["period"] == f"week:{first.isoformat()}":
            ops.post(f"/ops/payouts/{p['id']}/advance", {"status": "processing"})
            ops.post(f"/ops/payouts/{p['id']}/advance", {"status": "paid", "payment_reference": "DEMO-TRANSFER-0001"})
    ops.post("/ops/performance-feedback", {"membership_id": daniel_m["id"], "rating": 5, "visible_to_expert": True,
                                           "comments": "Clear, well-argued reviews. Keep explaining low scores this way."})

    # Async interview for Tom (under review after an 80% quiz)
    tpl = ops.post("/ops/interview-templates", {"name": "Python reviewer screen", "questions": [
        {"id": "q1", "prompt": "Walk through how you would review a function that mutates a default argument.",
         "guidance": "Look for: identifies shared default, proposes None sentinel, mentions tests."},
        {"id": "q2", "prompt": "How do you decide whether an AI-written solution is 'good enough' versus needs a rewrite?"},
    ]})
    ops.post("/ops/interviews", {"template_id": tpl["id"], "expert_id": tom.id})

    # Compliance and proposals: a project that prohibits AI-written briefs, with a versioned policy, a published
    # multi-step proposal form, and two submitted proposals whose briefs overlap (an integrity signal for review).
    lexicon = ops.post("/ops/projects", {"name": "Lexicon legal briefs", "description": "Experts propose and write legal "
                                         "reasoning briefs for model evaluation.", "capacity": 6, "mandatory_skills": [],
                                         "default_rate": 60, "currency": "USD", "weekly_hours": 8})
    ops.post(f"/ops/projects/{lexicon['id']}/policy", {
        "rules": {"ai_written_briefs_prohibited": True},
        "declarations": [{"id": "client_nda", "text": "I will treat the client's prompts and examples as confidential."}],
        "notes": "Client requires briefs written without AI assistance."})
    form = ops.post(f"/ops/projects/{lexicon['id']}/proposal-forms", {
        "title": "Lexicon brief proposal", "instructions": "Propose one reasoning brief. Two open proposals per expert at most.",
        "sections": [
            {"id": "about", "title": "About you", "fields": [
                {"id": "name", "type": "short_text", "label": "Your name", "required": True, "prefill": "full_name"},
                {"id": "years", "type": "numeric", "label": "Years of relevant experience", "min": 0, "max": 60, "prefill": "years_experience"},
                {"id": "profile_link", "type": "url", "label": "Professional profile (optional)", "prefill": "linkedin_url"}]},
            {"id": "brief", "title": "Your brief", "fields": [
                {"id": "area", "type": "single_select", "label": "Area of law", "required": True,
                 "options": [{"id": "contract", "text": "Contract law"}, {"id": "employment", "text": "Employment law"}]},
                {"id": "pitch", "type": "long_text", "label": "Brief outline", "required": True, "max_words": 400,
                 "help": "What should the model reason about, and what would a strong answer include?"}]}],
        "roles": [{"id": "writer", "label": "Brief writer"}, {"id": "reviewer", "label": "Brief reviewer"}],
        "categories": [{"id": "contract", "label": "Contract law", "quota": 3}, {"id": "employment", "label": "Employment law", "quota": 3}],
        "max_open_per_expert": 2})
    ops.post(f"/ops/proposal-forms/{form['id']}/publish")
    outline = ("The model should decide whether a late delivery clause excuses the supplier when the delay was caused by a "
               "subcontractor strike. A strong answer identifies the force majeure clause, checks whether strikes are "
               "listed, distinguishes the supplier's own workforce from a subcontractor, considers whether the supplier "
               "took reasonable steps to mitigate, and explains the remedies available to the buyer if the clause does not apply.")
    for who, answer in ((maya, outline), (priya, outline.replace("A strong answer", "A good answer"))):
        prop = who.post(f"/me/proposal-forms/{form['id']}/proposals", {"role": "writer", "category": "contract"})
        keys = [d["key"] for d in who.get(f"/me/proposals/{prop['id']}")["required_declarations"]]
        who.post(f"/me/proposals/{prop['id']}/submit", {"answers": {"area": "contract", "pitch": answer}, "declarations": keys})



def seed_state() -> str:
    """'empty', 'complete', or 'partial' (an earlier run failed part-way)."""
    with SessionLocal() as db:
        ops_id = db.scalar(select(User.id).where(User.email == OPS_EMAIL))
        if ops_id is None:
            return "empty"
        if not db.scalar(select(AuditEvent.id).where(AuditEvent.action == STARTED_ACTION, AuditEvent.actor_id == ops_id).limit(1)):
            return "foreign"  # an account with the demo email that this seeder did not create
        done = db.scalar(select(AuditEvent.id).where(AuditEvent.action == DONE_ACTION).limit(1))
        return "complete" if done else "partial"


def mark_complete() -> None:
    with SessionLocal() as db:
        ops_id = db.scalar(select(User.id).where(User.email == OPS_EMAIL))
        db.add(AuditEvent(actor_id=ops_id, entity_type="system", entity_id=ops_id, action=DONE_ACTION, meta={}))
        db.commit()


def seed() -> None:
    state = seed_state()
    if state == "complete":
        print("Demo data already present; use --reset to rebuild.")
        return
    if state == "foreign":
        raise SystemExit("Refusing to seed: this database already holds data the demo seed did not create.")
    if state == "partial":
        raise SystemExit("A previous demo seed did not finish. Run `python -m seed --reset` (with SEED_DEMO=1) to rebuild.")
    # Never add the publicly documented demo accounts to a database that already holds other data.
    if not database_is_empty():
        raise SystemExit("Refusing to seed: this database already holds data the demo seed did not create.")
    pools = base_data()
    ops = Client()
    ops.post("/auth/login", {"email": OPS_EMAIL, "password": PASSWORD})
    ops.post("/ops/contracts", {"name": "Master Services Agreement", "body": MSA})

    py = ops.post("/ops/assessments", PY_QUIZ)["latest"]["id"]
    clin = ops.post("/ops/assessments", CLINICAL)["latest"]["id"]
    fin = ops.post("/ops/assessments", FIN_QUIZ)["latest"]["id"]

    def project(**kw):
        return ops.post("/ops/projects", {"currency": "USD", **kw})

    atlas = project(name="Atlas: AI code evaluation", client_name="Northwind AI (fictional)", capacity=4,
                    description="Review and rank Python solutions written by a code model; write corrected reference solutions.",
                    mandatory_skills=["Python"], preferred_skills=["SQL", "Code review", "PyTorch"], domains=["Software engineering"],
                    min_years_experience=3, default_rate=65, weekly_hours=15, assessment_version_ids=[py])
    meridian = project(name="Meridian: clinical answer review", client_name="Helix Health (fictional)", capacity=3,
                       description="Physicians grade a medical assistant's answers for safety and accuracy.",
                       mandatory_skills=["Clinical medicine"], preferred_skills=["Medical writing"], domains=["Medicine"],
                       min_years_experience=5, default_rate=120, weekly_hours=10, assessment_version_ids=[clin])
    orion = project(name="Orion: Python tutoring dataset", client_name="Northwind AI (fictional)", capacity=2,
                    description="Write step-by-step Python tutoring dialogues.", mandatory_skills=["Python"], domains=["Software engineering"],
                    default_rate=55, weekly_hours=10)
    ledger = project(name="Ledger: financial reasoning eval", client_name="Quanta Bank (fictional)", capacity=2,
                     description="Build valuation questions with worked answers.", mandatory_skills=["Financial modelling"], domains=["Finance"],
                     default_rate=90, weekly_hours=8)

    def job(**kw):
        return ops.post("/ops/jobs", {"pay_unit": "hour", "currency": "USD", "location": "Remote", **kw})

    swe = job(job_type="evergreen", pool_id=pools["swe"], title="Software Engineers: AI code evaluation",
              summary="Review, rank and fix code written by AI models. Flexible hours.", domain="Software engineering",
              description="Join our pool of engineers who evaluate AI-written code. You'll compare solutions, find bugs and write reference answers.",
              requirements=["3+ years professional Python", "Comfortable reading unfamiliar code"], skills=["Python", "Code review"],
              pay_min=45, pay_max=75, weekly_hours="10-20", assessment_version_ids=[py])
    med = job(job_type="evergreen", pool_id=pools["med"], title="Physicians: medical AI evaluation",
              summary="Licensed doctors grade AI medical answers for safety.", domain="Medicine",
              description="Use your clinical judgement to find unsafe or inaccurate AI answers and write better ones.",
              requirements=["Full medical licence", "5+ years post-qualification"], skills=["Clinical medicine"],
              pay_min=100, pay_max=150, weekly_hours="5-10", assessment_version_ids=[clin])
    finj = job(job_type="evergreen", pool_id=pools["fin"], title="Finance experts: valuation and accounting",
               summary="Analysts and accountants who write and check financial reasoning tasks.", domain="Finance",
               requirements=["CFA, ACA or equivalent experience"], skills=["Financial modelling", "IFRS"],
               pay_min=70, pay_max=110, weekly_hours="5-15", assessment_version_ids=[fin])
    legal = job(job_type="evergreen", pool_id=pools["fin"], title="Lawyers: contract review",
                summary="Qualified lawyers review AI-drafted contract clauses. No test: we review your profile.", domain="Law",
                skills=["Contract law"], pay_min=90, pay_max=140, weekly_hours="5-10")
    atlas_job = job(job_type="project", project_id=atlas["id"], title="Python Code Reviewer: Project Atlas",
                    summary="Short project reviewing model-written Python. Starts next week.", domain="Software engineering",
                    skills=["Python", "Code review"], pay_min=60, pay_max=70, weekly_hours="15", assessment_version_ids=[py])
    job(job_type="evergreen", title="Linguists: Spanish (Latin America)", summary="Native speakers to rate translation quality.",
        domain="Languages", skills=["Translation", "Linguistics"], pay_min=30, pay_max=45)  # stays draft
    for j in (swe, med, finj, legal, atlas_job):
        ops.post(f"/ops/jobs/{j['id']}/publish")

    def accept(app: dict):
        ops.post(f"/ops/applications/{app['id']}/decision", {"decision": "accept"})

    def offer(e: Expert, app: dict | None, rate):
        ops.post("/ops/offers", {"expert_id": e.id, "application_id": app["id"] if app else None, "rate": rate, "currency": "USD"})

    def through_quiz(e: Expert, job_id: str, answers: dict) -> dict:
        app = e.apply(job_id)
        for step in app["steps"]:
            e.take(step["requirement_id"], answers)
        return e.get(f"/me/applications/{app['id']}")

    def review_written(e: Expert, score: int):
        for r in ops.get("/ops/reviews"):
            if r["expert_id"] == e.id:
                ops.post(f"/ops/attempts/{r['id']}/review", {"outcome": "passed" if score >= 70 else "failed", "final_score": score,
                                                              "reason": "Written case reviewed by Olivia: clear escalation advice."})

    def invite_assign(e: Expert, proj: dict, rate):
        m = ops.post(f"/ops/projects/{proj['id']}/invitations", {"expert_id": e.id, "rate": rate, "currency": "USD", "weekly_hours": proj.get("weekly_hours")})
        keys = [d["key"] for d in e.get(f"/me/memberships/{m['id']}/declarations")]
        e.post(f"/me/invitations/{m['id']}/respond", {"accept": True, "declarations": keys})
        drain()
        ops.post(f"/ops/memberships/{m['id']}/assign")
        return m

    def full(key, job_id, answers, rate, written_score=None):
        e = Expert(key).confirm(hourly_rate_expectation=rate)
        app = through_quiz(e, job_id, answers)
        if written_score is not None:
            review_written(e, written_score)
        accept(app)
        offer(e, app, rate)
        e.onboard(verify_with=ops)
        return e

    print("Seeding experts…")
    # Fully onboarded with history
    maya = full("maya", swe["id"], PY_RIGHT, 60)
    m = invite_assign(maya, orion, 55)
    ops.post(f"/ops/memberships/{m['id']}/end", {"action": "complete", "rating": 5, "reason": "Excellent dialogues, delivered early."})
    ops.post(f"/ops/projects/{orion['id']}/status", {"status": "closed"})

    sofia = full("sofia", finj["id"], FIN_RIGHT, 95)
    m = invite_assign(sofia, ledger, 90)
    ops.post(f"/ops/memberships/{m['id']}/end", {"action": "complete", "rating": 4, "reason": "Strong valuation questions."})
    ops.post(f"/ops/projects/{ledger['id']}/status", {"status": "closed"})

    daniel = full("daniel", swe["id"], PY_RIGHT, 70)
    daniel_m = invite_assign(daniel, atlas, 68)
    carlos = full("carlos", swe["id"], {**PY_RIGHT, "q5": "b"}, 60)
    m = invite_assign(carlos, atlas, 62)
    ops.post(f"/ops/memberships/{m['id']}/end", {"action": "remove", "reason": "Availability dropped to 3 h/week; asked to step back. Happy to re-invite."})
    full("lucas", swe["id"], {**PY_RIGHT, "q5": "b"}, 55)

    priya = full("priya", med["id"], CLIN_ANSWERS, 130, written_score=88)
    priya_m = invite_assign(priya, meridian, 120)

    # Mid-pipeline
    tom = Expert("tom").confirm()
    through_quiz(tom, swe["id"], {**PY_RIGHT, "q2": ["a"]})          # 80% -> under review
    jon = Expert("jon").confirm()
    through_quiz(jon, swe["id"], PY_RIGHT)                             # under review, but see duplicate below
    Expert("jon", cv_file="jon.pdf", email="john.smyth@example.com", name="John Smyth")   # same CV, similar email -> integrity signals
    grace = Expert("grace").confirm()
    grace.apply(swe["id"])                                             # assessing, quiz not started
    ravi = Expert("ravi").confirm()
    through_quiz(ravi, swe["id"], PY_WRONG)
    ravi_app = ravi.get("/me/applications")[0]
    ravi.take(next(s for s in ravi_app["steps"])["requirement_id"], {**PY_WRONG, "q1": "b"})  # second fail -> auto-reject
    samuel = Expert("samuel").confirm()
    through_quiz(samuel, med["id"], CLIN_ANSWERS)                      # written answer awaiting review

    # Onboarding, stuck at different steps
    james = Expert("james").confirm()
    app = james.apply(legal["id"])
    accept(app)
    offer(james, app, 120)                                             # offer sent, not yet accepted
    hannah = Expert("hannah").confirm()
    app = through_quiz(hannah, med["id"], CLIN_ANSWERS)
    review_written(hannah, 81)
    accept(app)
    offer(hannah, app, 110)
    hannah.onboard()                                                   # ID uploaded, awaiting ops verification
    aisha = Expert("aisha").confirm()
    app = through_quiz(aisha, finj["id"], FIN_RIGHT)
    accept(app)
    offer(aisha, app, 75)
    aisha.onboard(verify_with=ops, sign=False)                         # MSA not signed yet

    Expert("mei")                                                      # CV parsed, profile not confirmed
    ops.post(f"/ops/experts/{tom.id}/notes", {"body": "Strong stats background; good fit for eval-design work if Python review goes well."})
    settle()
    final_product_demo(ops, pools, swe=swe, atlas=atlas, meridian=meridian, atlas_job=atlas_job, daniel=daniel, priya=priya,
                       maya=maya, lucas_email=BY_KEY["lucas"]["email"], tom=tom, daniel_m=daniel_m, priya_m=priya_m)
    connected_demo(ops)
    scoped_demo(ops, admin_email=OPS_EMAIL, finance_email=FINANCE_EMAIL, password=PASSWORD)
    settle()  # the final-product demo queues work too (e.g. the new project's embedding); finish it before marking done
    mark_complete()
    print(f"Done. Ops: {OPS_EMAIL} / {PASSWORD} · Expert: maya.chen@example.com / {PASSWORD}")


def _drain_queue(sqs, url: str, timeout_s: int = 150) -> None:
    """Delete every message, including in-flight and delayed ones once they become visible again.
    Stop the worker first (README), otherwise it can hold deliveries until their visibility timeout ends."""
    import time

    deadline = time.monotonic() + timeout_s
    names = ["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible", "ApproximateNumberOfMessagesDelayed"]
    while True:
        while msgs := sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=1).get("Messages", []):
            res = sqs.delete_message_batch(QueueUrl=url, Entries=[{"Id": str(i), "ReceiptHandle": m["ReceiptHandle"]} for i, m in enumerate(msgs)])
            if res.get("Failed"):
                raise SystemExit(f"Could not delete queue messages: {res['Failed']}")
        attrs = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=names)["Attributes"]
        left = sum(int(attrs.get(n, 0)) for n in names)
        if left == 0:
            return
        if time.monotonic() > deadline:
            raise SystemExit(f"Queue still holds {left} message(s) (in flight or delayed). Stop the worker and retry the reset.")
        time.sleep(2)


LOCAL_SQS_HOSTS = LOCAL_S3_HOSTS - {"minio"} | {"elasticmq"}


def assert_local_cleanup_targets() -> None:
    """Reset deletes every object in the bucket and drains the queues, so those must be the local demo services.

    The database check alone does not prove that: a demo database could be pointed at a real bucket or queue.
    """
    s = get_settings()
    problems = []
    if s.storage_backend == "s3":
        host = urlparse(s.s3_endpoint_url or "").hostname
        if host not in LOCAL_S3_HOSTS:
            problems.append(f"S3_ENDPOINT_URL host {host!r} is not a local store {sorted(LOCAL_S3_HOSTS)}")
    if s.sqs_queue_url or s.sqs_dlq_url:
        for name, url in (("SQS_ENDPOINT_URL", s.sqs_endpoint_url), ("SQS_QUEUE_URL", s.sqs_queue_url),
                          ("SQS_DLQ_URL", s.sqs_dlq_url)):
            if name == "SQS_ENDPOINT_URL" or url:
                host = urlparse(url or "").hostname
                if host not in LOCAL_SQS_HOSTS:
                    problems.append(f"{name} host {host!r} is not a local broker {sorted(LOCAL_SQS_HOSTS)}")
    if problems:
        raise SystemExit("Refusing to reset: " + "; ".join(problems) + ".")


def clear_files_and_queue() -> None:
    """Uploaded CVs and ID documents live outside Postgres; a reset must remove them too."""
    s = get_settings()
    if s.storage_backend == "local":
        import shutil

        errors = []
        shutil.rmtree(s.local_storage_dir, onexc=lambda fn, path, exc: errors.append(f"{path}: {exc}"))  # noqa: B023
        if errors and not (len(errors) == 1 and "No such file" in errors[0]):
            raise SystemExit(f"Could not delete stored files ({errors[0]}); reset stopped.")
    else:
        storage = get_storage()
        paginator = storage.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=storage.bucket):
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if keys:
                res = storage.client.delete_objects(Bucket=storage.bucket, Delete={"Objects": keys, "Quiet": True})
                if res.get("Errors"):
                    raise SystemExit(f"Could not delete {len(res['Errors'])} stored object(s), e.g. {res['Errors'][0]}; reset stopped.")
    # Keyed to the configured broker, not the current worker mode: queues written in SQS mode keep their
    # backlog even if the stack has since been switched to QUEUE_BACKEND=db.
    if s.sqs_queue_url or s.sqs_dlq_url:
        import boto3

        creds = {"aws_access_key_id": s.sqs_access_key_id, "aws_secret_access_key": s.sqs_secret_access_key} if s.sqs_access_key_id else {}
        sqs = boto3.client("sqs", endpoint_url=s.sqs_endpoint_url, region_name=s.aws_region, **creds)
        for url in filter(None, [s.sqs_queue_url, s.sqs_dlq_url]):
            _drain_queue(sqs, url)


def database_is_empty() -> bool:
    tables = [t for t in inspect(engine).get_table_names() if t != "alembic_version"]
    with engine.connect() as conn:
        return all(conn.execute(text(f'SELECT NOT EXISTS (SELECT 1 FROM "{t}")')).scalar() for t in tables)


def assert_demo_target() -> None:
    """Reset is destructive: only allow it on an empty database or one this seeder created."""
    # An email match alone proves nothing (public registration accepts any email). The seed-start marker is an
    # audit event only this seeder writes, committed in the same transaction as the demo ops user.
    if "audit_events" in inspect(engine).get_table_names():
        with SessionLocal() as db:
            if db.scalar(select(AuditEvent.id).join(User, User.id == AuditEvent.actor_id)
                         .where(AuditEvent.action == STARTED_ACTION, User.email == OPS_EMAIL).limit(1)):
                return  # created by this seed (complete or partial)
    if not database_is_empty():
        raise SystemExit("Refusing to reset: this database holds data the demo seed did not create.")


def reset() -> None:
    assert_demo_target()
    assert_local_cleanup_targets()
    # Drop the completion marker first: if anything below fails, a later normal start sees a partial seed and
    # refuses to serve until the reset is finished, instead of trusting records that point at deleted files.
    with engine.begin() as conn:
        if "audit_events" in inspect(conn).get_table_names():
            conn.execute(text("DELETE FROM audit_events WHERE action = :a"), {"a": DONE_ACTION})
    # External cleanup first: if it is interrupted, the database still identifies itself as demo and reset can be rerun.
    clear_files_and_queue()
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    migrate()


def main() -> None:
    if os.environ.get("SEED_DEMO") != "1":
        print("SEED_DEMO is not 1: skipping demo data.")
        return
    if os.environ.get("ENVIRONMENT") != "local":
        raise SystemExit("Refusing to seed: set ENVIRONMENT=local explicitly (Compose does this for the demo stack).")
    # One seeder at a time; a second concurrent run waits, then sees the completed marker.
    with engine.connect() as lock_conn:
        lock_conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": LOCK_ID})
        try:
            if "--scoped" in sys.argv:
                if "--migrate" in sys.argv:
                    migrate()
                # Additive only: PR #6 team access and staffing-interest demo data on an existing demo database.
                if seed_state() != "complete":
                    raise SystemExit("--scoped needs a completed demo seed; run the normal seed first.")
                ops = Client()
                ops.post("/auth/login", {"email": OPS_EMAIL, "password": PASSWORD})
                scoped_demo(ops, admin_email=OPS_EMAIL, finance_email=FINANCE_EMAIL, password=PASSWORD)
                settle()
                return
            if "--connected" in sys.argv:
                if "--migrate" in sys.argv:
                    migrate()
                # Additive only: adds the PR #5 demo data to an existing, completed demo database. Never resets.
                if seed_state() != "complete":
                    raise SystemExit("--connected needs a completed demo seed; run the normal seed first.")
                ops = Client()
                ops.post("/auth/login", {"email": OPS_EMAIL, "password": PASSWORD})
                connected_demo(ops)
                settle()
                return
            if "--reset" in sys.argv:
                reset()
            elif "--migrate" in sys.argv:
                migrate()
            seed()
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_ID})


if __name__ == "__main__":
    main()
