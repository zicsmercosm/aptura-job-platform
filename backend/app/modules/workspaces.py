"""Expert workspaces that connect existing records: the application detail page and the Project Hub.

Read-only aggregation over existing services; nothing here changes state. Every read is scoped to the session's
expert (an application or membership of someone else is a 404), and Project Hub resources go through
hub.visible_resources, so applicants never see team-only resources.

Rates are labelled by what they are:
- advertised: the job's published range, not an offer;
- offered / accepted: the platform offer or the project's engagement terms, each with its own status. Accepted terms
  are versioned snapshots (EngagementTerms); a project's default rate changing later never rewrites them.
Nothing is presented as guaranteed earnings."""
import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import get_db
from app.core.errors import not_found
from app.core.security import require_expert
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile

router = APIRouter(prefix="/api/v1", tags=["workspaces"])

STATUS_ORDER = ("submitted", "assessing", "under_review", "accepted")
EARNINGS_NOTE = "Rates are what was agreed for work you do; they are not a guarantee of hours, tasks or earnings."


def _iso(d):
    return d.isoformat() if d else None


def _money(v):
    return str(v) if v is not None else None


def _timeline(db: Session, entity_type: str, entity_id: uuid.UUID, labels: dict[str, str]) -> list[dict]:
    from app.modules.audit.models import AuditEvent

    rows = db.scalars(select(AuditEvent).where(AuditEvent.entity_type == entity_type, AuditEvent.entity_id == entity_id)
                      .order_by(AuditEvent.created_at)).all()
    out = []
    for r in rows:
        label = labels.get(r.to_state or "") or labels.get(r.action)
        if label:
            out.append({"at": _iso(r.created_at), "label": label, "state": r.to_state})
    return out


APP_LABELS = {"applied": "Application submitted", "assessing": "Assessment steps started", "under_review": "Steps complete: ops review",
              "accepted": "Accepted", "rejected": "Closed", "withdrawn": "Withdrawn"}


def _next_action(app, steps: list, interviews: list, readiness, offer) -> dict:
    if app.status == "withdrawn":
        return {"label": "This application was withdrawn", "link": "/expert/jobs"}
    if app.status == "rejected":
        return {"label": "This application is closed. Browse other opportunities", "link": "/expert/jobs"}
    open_app = app.status in ("assessing", "under_review", "submitted")
    # Steps only matter while the application is open; after acceptance an expired step is not a retake request.
    for s in steps if open_app else []:
        if s.status in ("pending", "expired"):
            return {"label": f"Complete the assessment '{s.name}'", "link": f"/expert/applications/{app.id}#steps"}
    for i in interviews if open_app else []:
        if i["status"] in ("pending", "expired", "in_progress"):
            link = f"/expert/interviews/{i['session']['id']}" if i.get("session") and i["status"] == "in_progress" else "/expert/interviews"
            return {"label": f"Complete the interview '{i['name']}'", "link": link}
    if app.status in ("assessing", "under_review", "submitted"):
        return {"label": "Nothing to do: our team is reviewing your application", "link": None}
    if offer and offer.status == "sent" and readiness.offer == "sent":  # readiness knows when a sent offer has expired
        return {"label": "Review and accept your offer", "link": "/expert/onboarding"}
    if readiness.blockers:
        return {"label": readiness.blockers[0].message, "link": "/expert/onboarding"}
    return {"label": "You're onboarded. Watch for project invitations", "link": "/expert/projects"}


@router.get("/me/applications/{app_id}/workspace")
def application_workspace(app_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    from app.modules.applications.models import Application
    from app.modules.applications.router import _interview_steps, _steps
    from app.modules.jobs.service import to_job_out
    from app.modules.onboarding.models import Offer
    from app.modules.onboarding.service import readiness
    from app.modules.projects.models import ProjectMembership

    e = experts.profile_for_user(db, user)
    app = db.get(Application, app_id)
    if app is None or app.expert_id != e.id:
        raise not_found("Application")
    job = app.job
    steps = _steps(db, app)
    interviews = _interview_steps(db, app)
    r = readiness(db, e.id)
    offer = db.scalar(select(Offer).where(Offer.expert_id == e.id).order_by(Offer.created_at.desc()).limit(1))
    m = db.scalar(select(ProjectMembership).where(ProjectMembership.expert_id == e.id, ProjectMembership.project_id == job.project_id)
                  .order_by(ProjectMembership.created_at.desc()).limit(1)) if job.project_id else None
    terms = m.current_terms if m else None
    reused = [{"kind": "assessment", "name": s.name} for s in steps if s.carried_over] + [
        {"kind": "interview", "name": f"{i['name']} (v{i['version']})"} for i in interviews if i["carried_over"]]
    # Referral: the job's own link, only for jobs that can be shared (never invite-only). Shown at the bottom.
    referral = None
    if job.status == "published" and job.visibility != "invite_only":
        referral = {"available": True, "create": f"/api/v1/me/referral-links/{job.id}",
                    "rule": "Credit goes to whoever brought someone to this job through this link. It doesn't give "
                            "anyone access to jobs they couldn't otherwise see."}
    current_step = STATUS_ORDER.index(app.status) if app.status in STATUS_ORDER else None
    return {
        "application": {"id": str(app.id), "status": app.status, "submitted_at": _iso(app.submitted_at),
                        "decided_at": _iso(app.decided_at), "decision_reason": app.decision_reason,
                        "progress": {"stages": ["Applied", "Assessments", "Review", "Accepted"], "current": current_step,
                                     "closed": app.status in ("rejected", "withdrawn")},
                        "timeline": _timeline(db, "application", app.id, APP_LABELS)},
        "job": to_job_out(db, job, expert_id=e.id).model_dump(mode="json"),
        "evergreen_note": None if job.project_id else (
            "This is an evergreen (talent pool) role: it isn't tied to one project yet. If you're accepted, you join the "
            "pool and may be invited to projects later, each with its own terms."),
        "assessments": [s.model_dump(mode="json") for s in steps],
        "interviews": interviews,
        "reused_qualifications": reused,
        "compensation": {
            "advertised": {"min": _money(job.pay_min), "max": _money(job.pay_max), "unit": job.pay_unit, "currency": job.currency,
                           "label": "Advertised range, not an offer"},
            "offer": ({"status": offer.status, "rate": _money(offer.rate), "currency": offer.currency, "unit": offer.rate_unit,
                       "label": "Platform offer" + (" (accepted)" if offer.status == "accepted" else "")}
                      if offer and (offer.application_id in (None, app.id)) else None),
            "project_terms": ({"version": terms.version, "rate": _money(terms.rate), "currency": terms.currency,
                               "unit": terms.rate_unit, "weekly_hours": terms.weekly_hours,
                               "status": "accepted" if terms.accepted_at else "offered",
                               "label": "Project engagement terms"} if terms else None),
            "note": EARNINGS_NOTE},
        "onboarding": {"ready": r.ready, "offer": r.offer, "identity": r.identity, "msa": r.msa,
                       "outstanding": [{"code": b.code, "message": b.message} for b in r.blockers],
                       "platform_note": "Identity verification and the MSA are done once and reused for every project."},
        "project": ({"id": str(job.project_id), "name": job.project.name, "membership_status": m.status if m else None,
                     "hub_link": f"/expert/projects/{job.project_id}" if m and m.status in ("invited", "requirements_pending", "ready", "assigned") else None}
                    if job.project_id else None),
        "next_action": _next_action(app, steps, interviews, r, offer),
        "links": {"job": f"/expert/jobs/{job.id}"},
        "referral": referral,
    }


@router.get("/me/projects/{project_id}/workspace")
def project_workspace(project_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    from app.modules.compliance import policy as cp
    from app.modules.earnings.models import WorkRecord
    from app.modules.earnings.service import record_out
    from app.modules.hub import service as hub
    from app.modules.onboarding.service import readiness
    from app.modules.projects.service import to_membership_out
    from app.modules.proposals.models import ProposalForm

    e: ExpertProfile = experts.profile_for_user(db, user)
    m = hub.membership(db, project_id, e.id)
    if m is None:
        raise not_found("Project")  # same answer for a project the expert isn't on
    p = m.project
    mo = to_membership_out(db, m, include_blockers=False)
    team = m.status in hub.TEAM
    resources = [hub.out(x) for x in hub.visible_resources(db, project_id, e.id)]
    grouped: dict[str, list] = {}
    for res in resources:
        grouped.setdefault(res["kind"], []).append(res)
    history = sorted(m.terms, key=lambda t: t.version)
    declarations = cp.project_declarations(db, project_id)
    missing = {d.key for d in cp.declared(db, "membership", m.id, declarations)}
    r = readiness(db, e.id)
    pp = cp.latest_project_policy(db, project_id)  # display: the rules are listed with the workflows they cover
    rules = cp.effective_rules(pp.rules if pp else None)
    steps = [s.model_dump(mode="json") for s in mo.steps]
    checklist = [
        {"label": "Platform identity verification", "done": r.identity == "verified", "scope": "platform", "link": "/expert/onboarding"},
        {"label": "Master services agreement", "done": r.msa == "signed", "scope": "platform", "link": "/expert/onboarding"},
        {"label": "Accept the project terms and declarations", "done": bool(m.current_terms and m.current_terms.accepted_at) and not missing,
         "scope": "project", "link": f"/expert/projects/{project_id}?tab=onboarding"},
        *[{"label": f"Project test: {s['name']}", "done": s["status"] == "satisfied", "scope": "project", "link": "/expert/projects"} for s in steps],
        *[{"label": f"Interview: {i['name']} (v{i['version']})", "done": i["status"] == "satisfied", "scope": "project",
           "link": "/expert/interviews"} for i in mo.interview_steps],
        *[{"label": f"Training: {t['title']}", "done": None, "scope": "project",
           "link": f"/expert/projects/{project_id}?tab=resources#resource-{t['id']}"}
          for t in grouped.get("training", [])],
    ]
    records = db.scalars(select(WorkRecord).where(WorkRecord.membership_id == m.id).order_by(WorkRecord.week_start.desc()).limit(12)).all() if team else []
    forms = db.scalars(select(ProposalForm).where(ProposalForm.project_id == project_id, ProposalForm.status == "published")).all()
    return {
        "project": {"id": str(p.id), "name": p.name, "client": p.client.name if p.client else None, "description": p.description,
                    "status": p.status, "start_date": _iso(p.start_date), "end_date": _iso(p.end_date),
                    "payment_frequency": p.payment_frequency,
                    "monthly_cutoff_day": p.monthly_cutoff_day if p.payment_frequency == "monthly" else None},
        "membership": {"id": str(m.id), "status": m.status, "invited_at": _iso(m.invited_at), "assigned_at": _iso(m.assigned_at),
                       "audience": "team" if team else "applicant",
                       "audience_note": None if team else "You'll see the full Project Hub once you're assigned to the team."},
        "terms": {
            "current": ({"version": m.current_terms.version, "role": m.current_terms.role, "rate": _money(m.current_terms.rate),
                         "currency": m.current_terms.currency, "rate_unit": m.current_terms.rate_unit,
                         "weekly_hours": m.current_terms.weekly_hours, "notes": m.current_terms.notes,
                         "status": "accepted" if m.current_terms.accepted_at else "offered",
                         "accepted_at": _iso(m.current_terms.accepted_at)} if m.current_terms else None),
            "history": [{"version": t.version, "rate": _money(t.rate), "currency": t.currency, "rate_unit": t.rate_unit,
                         "weekly_hours": t.weekly_hours, "accepted_at": _iso(t.accepted_at)} for t in history],
            "payment_schedule": {"weekly": "Paid weekly for the previous Saturday-to-Friday week",
                                 "monthly": f"Paid monthly; work up to day {p.monthly_cutoff_day} counts for that month",
                                 "on_acceptance": "Paid when the work is accepted"}.get(p.payment_frequency, p.payment_frequency),
            "note": EARNINGS_NOTE,
        },
        "onboarding": {
            "checklist": checklist, "ready_for_assignment": m.status in ("ready", "assigned"),
            "declarations": [d.out() | {"made": d.key not in missing} for d in declarations],
            "policies": [{"id": k, "label": cp.RULE_LABELS[k]} for k, v in rules.items() if v and k in cp.RULE_LABELS],
            "policy_applies_to": list(pp.applies_to if pp.applies_to is not None else cp.WORKFLOWS) if pp else [],
        },
        "qualifications": {"assessments": steps, "interviews": mo.interview_steps},
        "resources": grouped,
        "proposal_forms": [{"id": str(f.id), "title": f.title, "version": f.version, "link": "/expert/proposals"} for f in forms],
        "earnings": {"available": team, "records": [record_out(db, x) for x in records],
                     "note": "Earnings for this project only. " + EARNINGS_NOTE},
        "support": {"link": f"/expert/support?category=project", "assistant": "Ask the help assistant on this page"},
        "server_now": clock.now().isoformat(),
    }
