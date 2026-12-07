"""Project context for the read-only ops assistant.

The project is chosen by the server, never by the question: it is the project selected in the switcher (validated
against the user's assignments on every request) or a project subject the user may access. A project named in the
question, an id pasted into it or a request to "switch to" another project changes nothing here.

Only aggregates and ops-authored text go to the model: counts, minutes, statuses, request notes, policy settings and
resource titles. No expert names, contact details, answers, documents, notes about experts or per-expert pay."""
from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.access.scope import Scope

# The deterministic ranking the talent and staffing pages use; the assistant explains it, it never ranks.
RANKING_HELP = {
    "how_fit_works": "Fit = weighted average of the known features only, divided by the weights of the known features. "
                     "Coverage shows how much of the weighting was known. Mandatory requirements are guards (an "
                     "expert who fails one is ineligible), not weights. Unknown KPIs stay unknown; they never count as 0.",
    "presets": "balanced, skills_first, quality_first, experience_first, or custom weights (whole numbers 0-100; "
               "a zero weight leaves that feature out).",
    "filters": "eligibility, ready to staff, minimum fit, minimum coverage, required skills, minimum spare hours next "
               "week, availability confirmed, qualified (expired passes count as missing), hide low evidence.",
    "sorting": "fit (eligibility first), coverage, spare hours, experience or name; unknown values sort last.",
}


def _money(rows) -> list[dict]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    for cur, amount in rows:
        out[cur] += Decimal(amount or 0)
    return [{"currency": c, "amount": str(a.quantize(Decimal("0.01")))} for c, a in sorted(out.items())]


def _missing(db, p, pp, workspace) -> list[str]:
    out = [] if pp else ["No project policy is published, so only the platform safeguards apply"]
    used = set(pp.template_ids or []) if pp else set()
    out += [f"recommended template not used: {t.title}" for t in workspace.available_templates(db, p)
            if workspace._recommended(t, p) and t.id not in used]
    return out


def project_context(db: Session, project_id: uuid.UUID) -> dict:
    from app.modules.applications.models import Application
    from app.modules.assessments.models import AssessmentRequirement
    from app.modules.compliance import policy as cp
    from app.modules.compliance import workspace
    from app.modules.compliance.models import PolicyTemplate, ProjectPolicyDraft, PolicyRequest
    from app.modules.earnings.models import WorkRecord
    from app.modules.hub.models import ProjectResource
    from app.modules.jobs.models import Job
    from app.modules.projects.models import Project, ProjectMembership
    from app.modules.workforce import calendar, interest, staffing
    from app.modules.workforce.models import StaffingRequest

    p = db.get(Project, project_id)
    workspace.ensure_defaults(db)
    week = calendar.next_week()
    members = db.scalars(select(ProjectMembership).where(ProjectMembership.project_id == project_id)).all()
    by_status = Counter(m.status for m in members)

    requests = db.scalars(select(StaffingRequest).where(StaffingRequest.project_id == project_id,
                                                        StaffingRequest.status.in_(("open", "partially_filled")))
                          .order_by(StaffingRequest.week_start).limit(10)).all()
    staffing_out = []
    for r in requests:
        s = staffing.summary(db, r)
        c = interest.counts(db, r)
        staffing_out.append({k: s[k] for k in ("week_start", "mode", "required_minutes", "accepted_minutes",
                                                "pending_minutes", "remaining_minutes", "required_tasks", "remaining_tasks", "skills", "urgency", "role",
                                                "status")} | {"interest": c["interest"],
                                                              "accepting_responses": c.get("accepting_responses")})

    apps = Counter(dict(db.execute(select(Application.status, func.count()).join(Job, Job.id == Application.job_id)
                                   .where(Job.project_id == project_id).group_by(Application.status)).all()))
    req_rows = db.execute(select(AssessmentRequirement.status, func.count())
                          .outerjoin(Application, Application.id == AssessmentRequirement.application_id)
                          .outerjoin(Job, Job.id == Application.job_id)
                          .outerjoin(ProjectMembership, ProjectMembership.id == AssessmentRequirement.membership_id)
                          .where((Job.project_id == project_id) | (ProjectMembership.project_id == project_id))
                          .group_by(AssessmentRequirement.status)).all()
    from app.modules.interviews.models import InterviewRequirement

    # Interviews block assignment too: count them with the same application and membership project filters.
    req_rows = list((Counter(dict(req_rows)) + Counter(dict(db.execute(
        select(InterviewRequirement.status, func.count())
        .outerjoin(Application, Application.id == InterviewRequirement.application_id)
        .outerjoin(Job, Job.id == Application.job_id)
        .outerjoin(ProjectMembership, ProjectMembership.id == InterviewRequirement.membership_id)
        .where((Job.project_id == project_id) | (ProjectMembership.project_id == project_id))
        .group_by(InterviewRequirement.status)).all()))).items())

    pp = cp.latest_project_policy(db, project_id)
    templates = []
    if pp and pp.template_ids:
        templates = [f"{t.title} v{t.version}" for t in db.scalars(select(PolicyTemplate).where(PolicyTemplate.id.in_(pp.template_ids)))]
    drafts = db.scalar(select(func.count()).select_from(ProjectPolicyDraft).where(
        ProjectPolicyDraft.project_id == project_id, ProjectPolicyDraft.status == "draft"))
    pending_requests = db.scalar(select(func.count()).select_from(PolicyRequest).where(
        PolicyRequest.project_id == project_id, PolicyRequest.status == "pending"))

    submitted = db.execute(select(WorkRecord.currency, WorkRecord.amount).where(
        WorkRecord.project_id == project_id, WorkRecord.status == "submitted")).all()
    resources = db.execute(select(ProjectResource.kind, ProjectResource.title).where(
        ProjectResource.project_id == project_id).order_by(ProjectResource.title).limit(15)).all()

    return {
        "project": {"name": p.name, "status": p.status, "pay_basis": p.pay_basis or "hour",
                    "minutes_per_task": {"min": p.task_minutes[0], "max": p.task_minutes[1]} if p.task_minutes else None},
        "next_week_start": week.isoformat(),
        "capacity": {"members_by_status": dict(by_status),
                     "committed_minutes_next_week": staffing.project_committed(db, project_id, week)},
        "staffing_requests_open": staffing_out,
        "applications_by_status": dict(apps),
        "qualification_requirements_by_status": {s: n for s, n in req_rows},
        "compliance": {"policy_version": pp.version if pp else None,
                       "applies_to": list(pp.applies_to) if pp and pp.applies_to else [],
                       "templates": templates,
                       "effective_rules": cp.effective_rules(pp.rules if pp else None),
                       "project_declarations": [d.out() for d in cp.project_declarations(db, project_id)],
                       "open_drafts": drafts, "custom_requests_pending": pending_requests,
                       # Approved options this project may use, and what looks missing. The assistant recommends and
                       # explains; publishing and approval stay with people.
                       "available_templates": [{"title": t.title, "summary": t.summary, "applies_to": list(t.applies_to or []),
                                                "recommended": workspace._recommended(t, p)}
                                               for t in workspace.available_templates(db, p)],
                       "missing": _missing(db, p, pp, workspace)},
        "financial_approvals": {"work_records_awaiting_approval": len(submitted),
                                "amount_awaiting_by_currency": _money(submitted),
                                "rule": "A work record is approved by someone other than the person who entered it."},
        "resources": [{"kind": k, "title": t} for k, t in resources],
        "ranking": RANKING_HELP,
    }


def portfolio_context(db: Session, scope: Scope) -> dict:
    """'All projects' view: one line per authorised project, so the answer can point at the right one."""
    from app.modules.projects.models import Project
    from app.modules.workforce import staffing
    from app.modules.workforce.models import StaffingRequest

    rows = db.scalars(select(Project).where(scope.where(Project.id)).order_by(Project.name).limit(25)).all()
    out = []
    for p in rows:
        reqs = db.scalars(select(StaffingRequest).where(StaffingRequest.project_id == p.id,
                                                        StaffingRequest.status.in_(("open", "partially_filled")))).all()
        out.append({"project": p.name, "status": p.status, "open_staffing_requests": len(reqs),
                    "remaining_minutes": sum(staffing.summary(db, r)["remaining_minutes"] for r in reqs)})
    return {"projects": out, "ranking": RANKING_HELP,
            "note": "Pick one project in the switcher for project details."}
