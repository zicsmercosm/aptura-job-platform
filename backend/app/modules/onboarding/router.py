import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import DomainError, not_found
from app.core.security import require_expert
from app.modules.access import resolve
from app.modules.access.scope import Scope, ops_scope, require_permission
from app.modules.applications.models import Application
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.experts.models import ExpertProfile
from app.modules.onboarding import service
from app.modules.onboarding.models import ContractTemplate, IdentityVerification, Offer

router = APIRouter(prefix="/api/v1", tags=["onboarding"])


class OfferIn(BaseModel):
    expert_id: uuid.UUID
    application_id: uuid.UUID | None = None
    rate: Decimal | None = Field(None, ge=0)
    currency: str = Field("USD", min_length=3, max_length=3)
    terms: str = Field("", max_length=4000)
    expires_in_days: int = Field(14, ge=1, le=90)


class RespondIn(BaseModel):
    accept: bool


class IdentityReviewIn(BaseModel):
    verify: bool
    reason: str | None = Field(None, max_length=1000)


class SignIn(BaseModel):
    template_id: uuid.UUID
    typed_name: str = Field(min_length=2, max_length=200)
    consent: bool


class TemplateIn(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=50, max_length=100000)


def _offer_out(o: Offer) -> dict:
    return {"id": str(o.id), "status": o.status, "rate": str(o.rate) if o.rate is not None else None, "currency": o.currency,
            "rate_unit": o.rate_unit, "terms": o.terms, "expires_at": o.expires_at.isoformat() if o.expires_at else None,
            "created_at": o.created_at.isoformat()}


@router.get("/me/onboarding")
def my_onboarding(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    p = experts.profile_for_user(db, user)
    r = service.readiness(db, p.id)
    offers = db.scalars(select(Offer).where(Offer.expert_id == p.id).order_by(Offer.created_at.desc())).all()
    idv = db.scalar(select(IdentityVerification).where(IdentityVerification.expert_id == p.id).order_by(IdentityVerification.created_at.desc()).limit(1))
    msa = service.current_msa(db)
    accepted_apps = db.scalar(select(Application.id).where(Application.expert_id == p.id, Application.status == "accepted").limit(1))
    return {
        "ready": r.ready,
        "has_accepted_application": bool(accepted_apps),
        "offer": r.offer,
        "offers": [_offer_out(o) for o in offers],
        "identity": {"status": r.identity, "reason": r.identity_reason, "document_type": idv.document_type if idv else None,
                     "provider_label": "Manual review by our operations team"},
        "msa": {"status": r.msa, "template": {"id": str(msa.id), "name": msa.name, "version": msa.version, "body": msa.body} if msa else None,
                "consent_text": service.CONSENT_TEXT, "full_name": p.full_name},
        "blockers": [{"code": b.code, "message": b.message} for b in r.blockers],
    }


@router.post("/me/offers/{offer_id}/respond")
def respond(offer_id: uuid.UUID, body: RespondIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    o = service.respond_offer(db, experts.profile_for_user(db, user), offer_id, body.accept, user)
    db.commit()
    return _offer_out(o)


@router.post("/me/identity", status_code=201)
async def submit_identity(file: UploadFile = File(...), document_type: str = Form("passport"),
                          user: User = Depends(require_expert), db: Session = Depends(get_db)):
    idv = service.submit_identity(db, experts.profile_for_user(db, user), file.filename or "id", await file.read(), document_type[:32], user)
    db.commit()
    return {"id": str(idv.id), "status": idv.status}


@router.post("/me/contracts/sign", status_code=201)
def sign(body: SignIn, request: Request, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    sc = service.sign_msa(db, experts.profile_for_user(db, user), body.template_id, body.typed_name, body.consent,
                          request.client.host if request.client else None, request.headers.get("user-agent"), user)
    db.commit()
    return {"id": str(sc.id), "signed_at": sc.signed_at.isoformat()}


# --- Ops ------------------------------------------------------------------------------------------

@router.post("/ops/offers", status_code=201)
def send_offer(body: OfferIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """An offer from a project job's application needs access to that project; a pool offer (no application or an
    evergreen job) is platform onboarding and needs talent.manage."""
    if body.application_id is not None:
        a = resolve.application(db, scope, body.application_id, lock_job=True)
        if a.expert_id != body.expert_id:
            raise DomainError("application_mismatch", "That application belongs to a different expert", 422)
    else:
        scope.require("talent.manage")
    o = service.send_offer(db, body.expert_id, body.application_id, body.rate, body.currency, body.terms, body.expires_in_days, scope.user)
    db.commit()
    return _offer_out(o)


@router.post("/ops/offers/{offer_id}/withdraw")
def withdraw(offer_id: uuid.UUID, reason: str = "", scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    offer = db.get(Offer, offer_id)
    if offer is None:
        raise not_found("Offer")
    scope.check(resolve.offer_project(db, offer, lock_job=True), "talent.manage", "Offer")
    o = service.withdraw_offer(db, offer_id, reason, scope.user)
    db.commit()
    return _offer_out(o)


@router.post("/ops/identity/{idv_id}/review")
def review_identity(idv_id: uuid.UUID, body: IdentityReviewIn, scope: Scope = Depends(require_permission("talent.manage")),
                    db: Session = Depends(get_db)):
    idv = service.review_identity(db, idv_id, body.verify, body.reason, scope.user)
    db.commit()
    return {"id": str(idv.id), "status": idv.status}


@router.get("/ops/onboarding")
def onboarding_board(scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    """Everyone accepted into the pool but not yet staffable, with exactly what each is waiting on. Talent-pool
    owners (admins, or talent.manage holders, with or without project assignments) see everyone in the All projects
    view, because platform onboarding (offer, identity, MSA) is theirs to run and they can review every identity in
    the queue; selecting one project narrows the board to it. Project ops see experts accepted for (or offered from)
    their projects' jobs, without the identity documents, which stay with platform onboarding."""
    from app.modules.jobs.models import Job

    platform = scope.platform("talent.manage")
    acc = select(Application.expert_id).join(Job, Job.id == Application.job_id).where(Application.status == "accepted")
    offers = select(Offer.expert_id).outerjoin(Application, Application.id == Offer.application_id).outerjoin(
        Job, Job.id == Application.job_id)
    if not (platform and scope.selection != "platform"):
        acc = acc.where(scope.where_or_platform(Job.project_id, "talent.manage"))
        offers = offers.where(scope.where_or_platform(Job.project_id, "talent.manage"))
    accepted = db.scalars(acc.distinct()).all()
    with_offer = db.scalars(offers.distinct()).all()
    pending_ids = db.scalars(select(IdentityVerification).where(IdentityVerification.status == "pending")).all()
    rows = []
    for eid in dict.fromkeys([*accepted, *with_offer]):
        e = db.get(ExpertProfile, eid)
        r = service.readiness(db, eid)
        stage = ("ready" if r.ready else "offer" if r.offer != "accepted" else "identity" if r.identity != "verified" else "msa")
        idv = next((i for i in pending_ids if i.expert_id == eid), None)
        rows.append({"expert_id": str(eid), "name": e.full_name, "headline": e.headline, "stage": stage, "ready": r.ready,
                     "offer": r.offer, "identity": r.identity, "msa": r.msa,
                     "pending_identity": {"id": str(idv.id), "document_id": str(idv.document_id), "document_type": idv.document_type} if idv and platform else None,
                     "blockers": [{"code": b.code, "message": b.message} for b in r.blockers]})
    order = {"offer": 0, "identity": 1, "msa": 2, "ready": 3}
    rows.sort(key=lambda x: (order[x["stage"]], x["name"]))
    return rows


@router.get("/ops/contracts")
def templates(_: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    ts = db.scalars(select(ContractTemplate).order_by(ContractTemplate.version.desc())).all()
    return [{"id": str(t.id), "name": t.name, "version": t.version, "is_current": t.is_current, "sha256": t.sha256,
             "created_at": t.created_at.isoformat(), "body": t.body} for t in ts]


@router.post("/ops/contracts", status_code=201)
def publish_template(body: TemplateIn, scope: Scope = Depends(require_permission("talent.manage")), db: Session = Depends(get_db)):
    t = service.publish_msa(db, body.name, body.body, scope.user)
    db.commit()
    return {"id": str(t.id), "version": t.version}
