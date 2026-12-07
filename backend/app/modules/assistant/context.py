"""Allowlisted, read-only context functions for the support assistant.

Each takes the expert resolved from the session (never an id from the browser or the model) and returns a small
snapshot of that expert's own records. None of them returns contact details, identity documents, banking data,
internal ops notes, AI analyses of the expert, answer keys, or anything about other experts."""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.applications.models import Application
from app.modules.assessments.models import AssessmentAttempt, AssessmentRequirement
from app.modules.compliance.models import SupportRequest
from app.modules.experts.models import ExpertProfile
from app.modules.hub import service as hub
from app.modules.projects.models import ProjectMembership
from app.modules.workforce import calendar
from app.modules.workforce import service as workforce

HELP = [
    {"id": "help:availability", "title": "Help: weekly availability", "link": "/expert",
     "text": f"Weeks run Saturday to Friday ({get_settings().operational_timezone} time). From Wednesday you confirm next week's hours: same, more, less or "
             "unavailable. If you don't answer, only your existing project commitments carry forward; spare hours are "
             "never assumed. Fewer hours than you are committed to is reviewed by the ops team."},
    {"id": "help:assessments", "title": "Help: assessments", "link": "/expert/applications",
     "text": "Each assessment has a time limit, a pass mark and a number of attempts. Before starting you acknowledge "
             "its policy (permitted tools, confidentiality). Written answers may get an AI-suggested score that a person "
             "reviews; uploaded files and links are always marked by a person. If you need an adjustment (for example "
             "extra time), ask Support before you start."},
    {"id": "help:payments", "title": "Help: payments", "link": "/expert/earnings",
     "text": "Work is recorded per Saturday-to-Friday week. Ops approve work records; payments move from pending to "
             "approved, processing and paid. Each project's payment policy (weekly or monthly with a cutoff) is in its "
             "Project Hub. Amounts in different currencies are shown separately."},
    {"id": "help:profile", "title": "Help: your profile", "link": "/expert/profile",
     "text": "Your profile is reused for every application. Every 90 days we ask you to confirm it's still accurate, "
             "edit it, or upload a new CV. You can ask Support for a copy, correction or deletion of your data."},
    {"id": "help:support", "title": "Help: contacting a person", "link": "/expert/support",
     "text": "A person on the ops team answers every Support request: adjustments, payments, projects, technical "
             "problems and data requests."},
]


def _src(id_, title, link, data):
    return {"id": id_, "title": title, "link": link, "data": data}


def my_profile(db: Session, e: ExpertProfile, _rid=None):
    info = workforce.profile_refresh(e)
    return _src("profile", "Your profile", "/expert/profile", {
        "profile_confirmed": e.profile_confirmed_at is not None, "headline": e.headline,
        "refresh_due": info["due"], "refresh_due_at": info["due_at"]})


def my_applications(db: Session, e: ExpertProfile, _rid=None):
    apps = db.scalars(select(Application).where(Application.expert_id == e.id).order_by(Application.submitted_at.desc()).limit(10)).all()
    rows = []
    for a in apps:
        pending = [r.version.definition.name for r in a.requirements if r.status == "pending"]
        rows.append({"job": a.job.title, "status": a.status, "pending_steps": pending})
    return _src("applications", "Your applications", "/expert/applications", {"applications": rows})


def my_assessments(db: Session, e: ExpertProfile, _rid=None):
    from app.modules.projects.models import ProjectMembership

    # Job applications and project tests (a project invitation's requirements hang off the membership).
    reqs = db.scalars(select(AssessmentRequirement).join(Application, Application.id == AssessmentRequirement.application_id)
                      .where(Application.expert_id == e.id, AssessmentRequirement.status == "pending")).all()
    project_reqs = db.scalars(select(AssessmentRequirement).join(ProjectMembership, ProjectMembership.id == AssessmentRequirement.membership_id)
                              .where(ProjectMembership.expert_id == e.id, AssessmentRequirement.status == "pending",
                                     ProjectMembership.status.in_(("invited", "requirements_pending", "ready")))).all()
    return _src("assessments", "Your pending assessments", "/expert/applications" if reqs or not project_reqs else "/expert/projects", {"pending": [
        {"name": r.version.definition.name, "time_limit_minutes": r.version.time_limit_minutes,
         "passing_score": r.version.passing_score, "for": "application"} for r in reqs] + [
        {"name": r.version.definition.name, "time_limit_minutes": r.version.time_limit_minutes,
         "passing_score": r.version.passing_score, "for": "project (see Projects)"} for r in project_reqs]})


def my_availability(db: Session, e: ExpertProfile, _rid=None):
    c = workforce.capacity(db, e.id, calendar.next_week())
    # Hours, not minutes: the model repeats the unit it is given, and experts think in hours.
    def h(m):
        return None if m is None else round(m / 60, 2)
    keep = ("week_start", "timezone", "source", "confirmed", "review_status")
    hours = {f"{k}_hours": h(c[f"{k}_minutes"]) for k in ("total", "committed", "reserved", "spare", "shortfall")}
    return _src("availability", "Your availability next week", "/expert", {k: c[k] for k in keep} | hours | {
        "commitments": [{"project": x["project_name"], "hours": h(x["total_minutes"])} for x in c["commitments"]],
        "prompt_phase": calendar.prompt_phase()})


def my_projects(db: Session, e: ExpertProfile, _rid=None):
    ms = db.scalars(select(ProjectMembership).where(ProjectMembership.expert_id == e.id,
                                                    ProjectMembership.status.in_(hub.INVITEES))).all()
    return _src("projects", "Your projects", "/expert/projects", {"projects": [
        {"project_id": str(m.project_id), "name": m.project.name, "status": m.status} for m in ms]})


def project_hub(db: Session, e: ExpertProfile, project_id: uuid.UUID | None):
    if project_id is None or hub.membership(db, project_id, e.id) is None:
        return None
    items = hub.visible_resources(db, project_id, e.id)
    return _src(f"hub:{project_id}", "Project Hub", f"/expert/projects/{project_id}", {"resources": [
        {"title": r.title, "kind": r.kind, "text": r.body[:1500], "url": r.url} for r in items]})


def my_support(db: Session, e: ExpertProfile, _rid=None):
    rows = db.scalars(select(SupportRequest).where(SupportRequest.expert_id == e.id).order_by(SupportRequest.created_at.desc()).limit(5)).all()
    return _src("support", "Your support requests", "/expert/support",
                {"requests": [{"category": r.category, "status": r.status, "resolution": r.resolution} for r in rows]})


def my_earnings(db: Session, e: ExpertProfile, _rid=None):
    try:
        from app.modules.earnings.service import expert_summary
    except ImportError:
        return None
    return _src("earnings", "Your earnings", "/expert/earnings", expert_summary(db, e))


FUNCTIONS = {
    "profile": my_profile, "applications": my_applications, "assessments": my_assessments,
    "availability": my_availability, "projects": my_projects, "project_hub": project_hub, "support": my_support,
    "earnings": my_earnings,
}

ROUTES = {  # canonical route key -> context functions always loaded on that page
    "dashboard": ("availability", "applications", "projects"),
    "applications": ("applications", "assessments"),
    "assessment": ("assessments",),
    "availability": ("availability",),
    "projects": ("projects",),
    "project": ("project_hub", "projects"),
    "profile": ("profile",),
    "earnings": ("earnings",),
    "support": ("support",),
}

KEYWORDS = {
    "availability": ("availab", "hours", "week", "capacity", "commit"),
    "applications": ("applic", "status", "applied", "job"),
    "assessments": ("assess", "test", "quiz", "attempt", "exam"),
    "projects": ("project", "team", "invitation"),
    "earnings": ("pay", "paid", "earn", "invoice", "rate", "money", "payment"),
    "profile": ("profile", "cv", "resume", "skill"),
    "support": ("support", "request", "ticket"),
}

HELP_KEYWORDS = {
    "help:availability": KEYWORDS["availability"], "help:assessments": KEYWORDS["assessments"],
    "help:payments": KEYWORDS["earnings"], "help:profile": KEYWORDS["profile"] + ("data", "delete", "privacy"),
    "help:support": ("human", "person", "support", "help", "contact"),
}


def active_attempt(db: Session, e: ExpertProfile) -> AssessmentAttempt | None:
    """Any attempt still in progress, even past its deadline: a late submission is still accepted (and marked
    late), so the assistant stays restricted until the attempt is closed."""
    return db.scalar(select(AssessmentAttempt).where(AssessmentAttempt.expert_id == e.id,
                                                     AssessmentAttempt.status == "in_progress").limit(1))


def gather(db: Session, e: ExpertProfile, route_key: str, message: str, project_id: uuid.UUID | None) -> list[dict]:
    text = message.lower()
    names = list(ROUTES.get(route_key, ()))
    names += [n for n, kws in KEYWORDS.items() if any(k in text for k in kws) and n not in names]
    if project_id and "project_hub" not in names:
        names.insert(0, "project_hub")
    out = []
    for n in names[:5]:
        s = FUNCTIONS[n](db, e, project_id)
        if s is not None:
            out.append(s)
    helps = [h for h in HELP if any(k in text for k in HELP_KEYWORDS[h["id"]])] or [HELP[-1]]
    for h in helps[:2]:
        out.append(_src(h["id"], h["title"], h["link"], {"text": h["text"]}))
    return out
