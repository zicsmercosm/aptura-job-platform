import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import current_user, require_expert, require_ops
from app.modules.auth.models import User
from app.modules.compliance import service
from app.modules.compliance.models import SupportRequest
from app.modules.compliance.notices import NOTICES
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile

router = APIRouter(prefix="/api/v1", tags=["compliance"])


class SupportIn(BaseModel):
    category: str
    message: str = Field(min_length=5, max_length=4000)
    context: dict = Field(default_factory=dict)


class ResolveIn(BaseModel):
    resolution: str = Field(min_length=2, max_length=4000)


@router.get("/notices")
def notices():
    return NOTICES


@router.get("/me/acknowledgements")
def my_acknowledgements(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {k: service.has_ack(db, user.id, k, n["version"]) for k, n in NOTICES.items()}


@router.post("/me/acknowledgements/{kind}", status_code=201)
def acknowledge(kind: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.acknowledge_notice(db, user, kind)
    db.commit()
    return {"kind": kind, "version": NOTICES[kind]["version"], "acknowledged": True}


@router.get("/me/support-requests")
def my_requests(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    e = experts.profile_for_user(db, user)
    rows = db.scalars(select(SupportRequest).where(SupportRequest.expert_id == e.id).order_by(SupportRequest.created_at.desc())).all()
    return [service.support_out(r) for r in rows]


@router.post("/me/support-requests", status_code=201)
def create_request(body: SupportIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    r = service.create_support_request(db, experts.profile_for_user(db, user), body.category, body.message, body.context, user)
    db.commit()
    return service.support_out(r)


@router.get("/ops/support-requests")
def ops_requests(status: str | None = "open", _: User = Depends(require_ops), db: Session = Depends(get_db)):
    stmt = select(SupportRequest, ExpertProfile.full_name).join(ExpertProfile, ExpertProfile.id == SupportRequest.expert_id)
    if status:
        stmt = stmt.where(SupportRequest.status == status)
    return [service.support_out(r, name) for r, name in db.execute(stmt.order_by(SupportRequest.created_at)).all()]


@router.post("/ops/support-requests/{request_id}/resolve")
def resolve(request_id: uuid.UUID, body: ResolveIn, user: User = Depends(require_ops), db: Session = Depends(get_db)):
    r = service.resolve_support_request(db, request_id, body.resolution, user)
    db.commit()
    return service.support_out(r)
