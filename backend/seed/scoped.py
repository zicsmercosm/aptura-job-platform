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
ATLAS, MERIDIAN = "Atlas: AI code evaluation", "Meridian: clinical answer review"

# email, name, projects (by name), delegated platform permissions
USERS: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("ops.atlas@aptura.dev", "Amara Okafor", (ATLAS,), ()),
    ("ops.meridian@aptura.dev", "Ben Hughes", (MERIDIAN,), ()),
    ("ops.multi@aptura.dev", "Carla Diaz", (ATLAS, MERIDIAN), ("talent.manage",)),
    ("ops.unassigned@aptura.dev", "Dev Malik", (), ()),
    ("compliance@aptura.dev", "Elena Rossi", (), ("compliance.manage",)),
)


def _done() -> bool:
    with SessionLocal() as db:
        return db.scalar(select(AuditEvent.id).where(AuditEvent.action == MARKER).limit(1)) is not None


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
        return
    print("Seeding project-scoped operations demo (team access, compliance templates, staffing interest)…")
    projects = {p["name"]: p for p in ops.get("/ops/projects")}
    for p in projects.values():
        ops.get(f"/ops/projects/{p['id']}/compliance")  # installs the default approved templates once
    atlas = projects.get(ATLAS)
    if atlas is not None:
        week = calendar.next_week().isoformat()
        req = ops.post(f"/ops/projects/{atlas['id']}/staffing-requests", {
            "week_start": week, "mode": "incremental", "hours": 400, "skills": ["Python"], "urgency": "urgent",
            "role": "Code reviewer", "notes": "Client launch: 400 extra review hours needed next week (demo data).",
            "opportunity_title": "Python code-evaluation sprint",
            "opportunity_summary": "Review and rank AI-written Python solutions. Remote, flexible hours.",
            "advertised_rate": 55, "advertised_currency": "USD", "rate_unit": "hour"})
        cands = ops.get(f"/ops/staffing-requests/{req['id']}/interest-candidates")["groups"]
        ask = [c["expert_id"] for group in ("member", "existing_expert", "talent_pool", "unconfirmed") for c in cands[group][:3]]
        if ask:
            ops.post(f"/ops/staffing-requests/{req['id']}/interest", {"expert_ids": ask})
    with SessionLocal() as db:
        admin = db.scalar(select(User).where(User.email == admin_email))
        db.add(AuditEvent(actor_id=admin.id, entity_type="system", entity_id=admin.id, action=MARKER, meta={}))
        db.commit()
    print("Ops logins (password as for the other demo users): " + ", ".join(e for e, *_ in USERS))
