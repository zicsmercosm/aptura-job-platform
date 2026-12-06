"""One aggregate for the expert home page. Every section reads the session's own expert only."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import require_expert
from app.modules.applications.models import Application
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.projects.models import ProjectMembership
from app.modules.sourcing import service as sourcing
from app.modules.workforce import calendar, staffing
from app.modules.workforce import service as workforce

router = APIRouter(prefix="/api/v1", tags=["dashboard"])


def _earnings(db, e) -> dict:
    try:
        from app.modules.earnings.service import expert_summary
    except ImportError:
        return {"available": False, "reason": "Earnings are not enabled in this build"}
    return expert_summary(db, e)


@router.get("/me/dashboard")
def dashboard(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = experts.profile_for_user(db, user)
    nxt = workforce.capacity(db, e.id, calendar.next_week())
    ms = db.scalars(select(ProjectMembership).where(ProjectMembership.expert_id == e.id)).all()
    apps = db.scalars(select(Application).where(Application.expert_id == e.id)).all()
    assessments = [{"application_id": str(a.id), "job": a.job.title, "step": r.version.definition.name,
                    "requirement_id": str(r.id)}
                   for a in apps if a.status == "assessing" for r in a.requirements if r.status == "pending"]
    return {
        "profile_confirmed": e.profile_confirmed_at is not None,
        "availability": {**nxt, "phase": "none" if nxt["confirmed"] else calendar.prompt_phase()},
        "commitments": nxt["commitments"],
        "active_projects": [{"membership_id": str(m.id), "project_id": str(m.project_id), "name": m.project.name}
                            for m in ms if m.status == "assigned"],
        "project_invitations": [{"membership_id": str(m.id), "project_id": str(m.project_id), "name": m.project.name,
                                 "status": m.status} for m in ms if m.status in ("invited", "requirements_pending")],
        "job_invitations": sourcing.my_invitations(db, e),
        "staffing_offers": [o for o in staffing.my_offers(db, e) if o["status"] == "offered"],
        "assessments": assessments,
        "recommendations": sourcing.recommendations(db, e, limit=5),
        "profile_refresh": workforce.profile_refresh(e),
        "earnings": _earnings(db, e),
    }
