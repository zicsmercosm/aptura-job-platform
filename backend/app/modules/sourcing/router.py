import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import not_found
from app.core.security import optional_user, require_expert
from app.modules.access import resolve
from app.modules.access.scope import Scope, ops_scope
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.jobs.models import Job
from app.modules.sourcing import service
from app.modules.sourcing.models import CampaignLink

router = APIRouter(prefix="/api/v1", tags=["sourcing"])


class InviteIn(BaseModel):
    expert_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    message: str = Field("", max_length=2000)


class LinkIn(BaseModel):
    job_id: uuid.UUID | None = None
    channel: Literal["inbound", "outbound", "agency"]
    label: str = Field(min_length=2, max_length=120)
    agency_name: str | None = Field(None, max_length=120)
    expires_at: datetime | None = None


def _job(db: Session, job_id: uuid.UUID) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise not_found("Job")
    return job


# --- Ops ------------------------------------------------------------------------------------------------------

@router.post("/ops/jobs/{job_id}/invitations", status_code=201)
def invite(job_id: uuid.UUID, body: InviteIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    service.invite(db, resolve.job(db, scope, job_id), body.expert_ids, body.message, scope.user)
    db.commit()
    return service.job_invitations(db, job_id)


@router.get("/ops/jobs/{job_id}/invitations")
def invitations(job_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.job(db, scope, job_id)
    return service.job_invitations(db, job_id)


@router.post("/ops/job-invitations/{invitation_id}/revoke")
def revoke(invitation_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    from app.modules.sourcing.models import JobInvitation

    found = db.get(JobInvitation, invitation_id)
    if found is None:
        raise not_found("Invitation")
    resolve.job(db, scope, found.job_id)
    inv = service.revoke(db, invitation_id, scope.user)
    db.commit()
    return {"id": str(inv.id), "status": inv.status}


@router.get("/ops/jobs/{job_id}/suggested-experts")
def suggested(job_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    return service.suggested_experts(db, resolve.job(db, scope, job_id))


@router.get("/ops/jobs/{job_id}/funnel")
def job_funnel(job_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.job(db, scope, job_id)
    return service.funnel(db, job_id)


def _link_scope(scope: Scope):
    """Links of jobs in view; general (job-less) links only for the talent-pool owner in an All/platform view."""
    in_view = select(Job.id).where(scope.where_or_platform(Job.project_id, "talent.manage"))
    clause = CampaignLink.job_id.in_(in_view)
    return clause | CampaignLink.job_id.is_(None) if scope.platform("talent.manage") else clause


@router.get("/ops/sourcing")
def sourcing_overview(scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    links = db.scalars(select(CampaignLink).where(_link_scope(scope)).order_by(CampaignLink.created_at.desc()).limit(200)).all()
    stats = service.link_stats(db, [x.id for x in links])
    return {"funnel": service.funnel(db, job_where=scope.where_or_platform(Job.project_id, "talent.manage"),
                                     include_jobless=scope.platform("talent.manage")),
            "links": [service.link_out(db, x, stats[x.id]) for x in links]}


@router.get("/ops/campaign-links")
def list_links(job_id: uuid.UUID | None = None, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    # Ops-made campaign and agency links come first, so a flood of expert referral links can never push them out of the
    # capped list (they are the ones ops copy and deactivate). Pagination is a documented follow-up.
    stmt = select(CampaignLink).where(_link_scope(scope)).order_by((CampaignLink.channel == "referral").asc(),
                                                                   CampaignLink.created_at.desc())
    if job_id:
        resolve.job(db, scope, job_id)
        stmt = stmt.where(CampaignLink.job_id == job_id)
    links = db.scalars(stmt.limit(500)).all()
    stats = service.link_stats(db, [x.id for x in links])
    return [service.link_out(db, x, stats[x.id]) for x in links]


@router.post("/ops/campaign-links", status_code=201)
def create_link(body: LinkIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    if body.job_id:
        resolve.job(db, scope, body.job_id)
    else:
        scope.require("talent.manage")  # a general sign-up campaign is a platform resource
    link = service.create_link(db, body.job_id, body.channel, body.label, body.agency_name, body.expires_at, scope.user)
    db.commit()
    return service.link_out(db, link)


@router.post("/ops/campaign-links/{link_id}/deactivate")
def deactivate(link_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    found = db.get(CampaignLink, link_id)
    if found is None:
        raise not_found("Link")
    if found.job_id:
        resolve.job(db, scope, found.job_id)
    else:
        scope.check(None, "talent.manage", "Link")
    link = service.deactivate(db, link_id, scope.user)
    db.commit()
    return service.link_out(db, link)


# --- Expert ---------------------------------------------------------------------------------------------------

@router.get("/me/job-invitations")
def my_invitations(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return service.my_invitations(db, experts.profile_for_user(db, user))


@router.post("/me/job-invitations/{invitation_id}/decline")
def decline(invitation_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    inv = service.decline(db, experts.profile_for_user(db, user), invitation_id)
    db.commit()
    return {"id": str(inv.id), "status": inv.status}


@router.get("/me/recommendations")
def my_recommendations(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return service.recommendations(db, experts.profile_for_user(db, user))


@router.post("/me/referral-links/{job_id}", status_code=201)
def my_referral_link(job_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    link = service.referral_link(db, experts.profile_for_user(db, user), _job(db, job_id))
    db.commit()
    return {"code": link.code, "path": f"/r/{link.code}"}


# --- Public ---------------------------------------------------------------------------------------------------

@router.get("/links/{code}")
def resolve_link(code: str, x_visitor_id: str | None = Header(None), user: User | None = Depends(optional_user),
            db: Session = Depends(get_db)):
    out = service.resolve(db, code, x_visitor_id, user)
    db.commit()
    return out
