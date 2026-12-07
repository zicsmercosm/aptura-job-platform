"""Demo data for PR #6 (project-scoped operations). Fictional and synthetic throughout.

Additive and idempotent: it adds operations users with explicit project assignments (nobody is given every project
automatically), gives the existing second approver (Marcus) the assignments and permission he needs, installs the
default compliance templates, and raises one staffing request with interest requests, then records a marker. A fresh
seed runs it at the end; an existing demo database gets it with `python -m seed --scoped` (never resets anything)."""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.security import hash_password
from app.modules.access import service as access
from app.modules.access.models import OpsPermission
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import User, UserRole
from app.modules.projects.models import Project
from app.modules.workforce import calendar

MARKER = "demo_seed_scoped_v1"
TASK_MARKER = "demo_seed_task_based_v1"
VELA = "Vela: per-task code review"
ATLAS, MERIDIAN = "Atlas: AI code evaluation", "Meridian: clinical answer review"

# email, name, projects (by name), delegated platform permissions
USERS: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("ops.atlas@aptura.dev", "Amara Okafor", (ATLAS,), ()),
    ("ops.meridian@aptura.dev", "Ben Hughes", (MERIDIAN,), ()),
    ("ops.multi@aptura.dev", "Carla Diaz", (ATLAS, MERIDIAN), ("talent.manage",)),
    ("ops.unassigned@aptura.dev", "Dev Malik", (), ()),
    ("compliance@aptura.dev", "Elena Rossi", (), ("compliance.manage",)),
)


def _done(marker: str = MARKER) -> bool:
    with SessionLocal() as db:
        return db.scalar(select(AuditEvent.id).where(AuditEvent.action == marker).limit(1)) is not None


def _mark(admin_email: str, marker: str) -> None:
    with SessionLocal() as db:
        admin = db.scalar(select(User).where(User.email == admin_email))
        db.add(AuditEvent(actor_id=admin.id, entity_type="system", entity_id=admin.id, action=marker, meta={}))
        db.commit()


def _existing_request(project_id: str, title: str, week_start: str) -> dict | None:
    """The demo staffing request from an earlier, interrupted run (its endpoint commits before the seed finishes), so a
    rerun resumes with it instead of creating a second request, opportunity cards and notifications. Only a request
    for the same week that still takes responses is reused: a rerun after it closed creates a usable one."""
    import uuid
    from datetime import date

    from app.modules.workforce.interest import accepting_responses
    from app.modules.workforce.models import StaffingRequest

    with SessionLocal() as db:
        rows = db.scalars(select(StaffingRequest).where(StaffingRequest.project_id == uuid.UUID(project_id),
                                                        StaffingRequest.opportunity_title == title,
                                                        StaffingRequest.week_start == date.fromisoformat(week_start))
                          .order_by(StaffingRequest.created_at)).all()
        rid = next((r.id for r in rows if accepting_responses(r)), None)
    return {"id": str(rid)} if rid else None


def task_demo(ops, *, admin_email: str) -> bool:
    """A task-based project (paid per accepted task; ops set 8-15 minutes per task) with a staffing request given in
    tasks, so experts see a range of tasks and earnings. Visible to admins (and Marcus); no project-ops assignment.
    Returns whether it added anything."""
    if _done(TASK_MARKER):
        return False
    print("Seeding a task-based demo project (Vela)…")
    existing = {p["name"]: p for p in ops.get("/ops/projects")}
    vela = existing.get(VELA) or ops.post("/ops/projects", {
        "name": VELA, "client_name": "Northwind AI (fictional)", "capacity": 10,
        "description": "Review short AI-written Python snippets, one task at a time. Paid per accepted review (demo data).",
        "mandatory_skills": ["Python"], "preferred_skills": ["Code review"], "domains": ["Software"],
        "default_rate": 4.5, "currency": "USD", "pay_basis": "task", "min_minutes_per_task": 8, "max_minutes_per_task": 15})
    week = calendar.next_week().isoformat()
    req = _existing_request(vela["id"], "Per-task Python review batch", week) or ops.post(f"/ops/projects/{vela['id']}/staffing-requests", {
        "week_start": week, "mode": "incremental", "tasks": 500, "skills": ["Python"],
        "role": "Task reviewer", "notes": "500 review tasks for next week (demo data).",
        "opportunity_title": "Per-task Python review batch",
        "opportunity_summary": "Short, self-contained Python reviews. Paid per accepted task; work when it suits you.",
        "advertised_rate": 4.5, "advertised_currency": "USD", "rate_unit": "task"})
    cands = ops.get(f"/ops/staffing-requests/{req['id']}/interest-candidates")["groups"]
    ask = [c["expert_id"] for group in ("existing_expert", "talent_pool", "unconfirmed") for c in cands[group][:3]]
    # Maya (the demo expert login) sees both an hourly and a per-task opportunity, when she is relevant.
    ask += [c["expert_id"] for g in cands.values() for c in g if c["name"] == "Maya Chen" and g is not cands.get("needs_qualification")]
    if ask:
        ops.post(f"/ops/staffing-requests/{req['id']}/interest", {"expert_ids": list(dict.fromkeys(ask))})
    _mark(admin_email, TASK_MARKER)
    return True


def ensure_access(admin_email: str, finance_email: str, password: str) -> None:
    with SessionLocal() as db:
        admin = db.scalar(select(User).where(User.email == admin_email))
        projects = {p.name: p.id for p in db.scalars(select(Project))}
        for email, name, project_names, perms in USERS:
            u = db.scalar(select(User).where(User.email == email))
            if u is None:
                u = User(email=email, password_hash=hash_password(password), full_name=name)
                u.roles.append(UserRole(role="ops"))
                db.add(u)
                db.flush()
            for pname in project_names:
                if pname in projects and access.active_assignment(db, u.id, projects[pname]) is None:
                    access.assign(db, u.id, projects[pname], admin, note="Demo assignment (synthetic)")
            _grant(db, u, perms, admin)
        # The existing second approver keeps working: explicit assignments to every demo project, plus payouts.
        marcus = db.scalar(select(User).where(User.email == finance_email))
        if marcus is not None:
            for pid in projects.values():
                if access.active_assignment(db, marcus.id, pid) is None:
                    access.assign(db, marcus.id, pid, admin, note="Demo: second approver for work records")
            _grant(db, marcus, ("finance.manage",), admin)
        db.commit()


def _grant(db, u: User, perms, admin: User) -> None:
    held = set(db.scalars(select(OpsPermission.permission).where(OpsPermission.user_id == u.id, OpsPermission.revoked_at.is_(None))))
    for perm in set(perms) - held:
        access.grant_permission(db, u.id, perm, admin)


def scoped_demo(ops, *, admin_email: str, finance_email: str, password: str) -> None:
    """`ops` is a signed-in admin client."""
    ensure_access(admin_email, finance_email, password)  # safe to repeat: fills in anything missing
    if _done():
        print("Project-scoped demo data already present (access checked).")
        if task_demo(ops, admin_email=admin_email):
            ensure_access(admin_email, finance_email, password)  # Marcus also gets the new project
        return
    print("Seeding project-scoped operations demo (team access, compliance templates, staffing interest)…")
    projects = {p["name"]: p for p in ops.get("/ops/projects")}
    for p in projects.values():
        ops.get(f"/ops/projects/{p['id']}/compliance")  # installs the default approved templates once
    atlas = projects.get(ATLAS)
    if atlas is not None:
        week = calendar.next_week().isoformat()
        req = _existing_request(atlas["id"], "Python code-evaluation sprint", week) or ops.post(f"/ops/projects/{atlas['id']}/staffing-requests", {
            "week_start": week, "mode": "incremental", "hours": 400, "skills": ["Python"], "urgency": "urgent",
            "role": "Code reviewer", "notes": "Client launch: 400 extra review hours needed next week (demo data).",
            "opportunity_title": "Python code-evaluation sprint",
            "opportunity_summary": "Review and rank AI-written Python solutions. Remote, flexible hours.",
            "advertised_rate": 55, "advertised_currency": "USD", "rate_unit": "hour"})
        cands = ops.get(f"/ops/staffing-requests/{req['id']}/interest-candidates")["groups"]
        ask = [c["expert_id"] for group in ("member", "existing_expert", "talent_pool", "unconfirmed") for c in cands[group][:3]]
        if ask:
            ops.post(f"/ops/staffing-requests/{req['id']}/interest", {"expert_ids": ask})
    _mark(admin_email, MARKER)
    if task_demo(ops, admin_email=admin_email):
        ensure_access(admin_email, finance_email, password)
    print("Ops logins (password as for the other demo users): " + ", ".join(e for e, *_ in USERS))
