"""Offers, manual identity verification and MSA signing. Readiness is derived from these credentials."""
import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_locked

from app.core import clock
from app.core.errors import Blocker, DomainError, conflict, forbidden, not_found
from app.core.state import IDENTITY, OFFER
from app.integrations.storage import get_storage
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts.integrity import check_document_signals
from app.modules.experts.models import ExpertDocument, ExpertProfile
from app.modules.notifications.service import notify, notify_ops
from app.modules.onboarding.models import ContractTemplate, IdentityVerification, Offer, SignedContract

ID_VALIDITY = timedelta(days=730)
ALLOWED_ID_TYPES = {b"%PDF-": "application/pdf", b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg"}


@dataclass
class Readiness:
    offer: str  # none | sent | accepted | declined | expired | withdrawn
    offer_id: uuid.UUID | None
    identity: str  # none | pending | verified | rejected | expired
    identity_reason: str | None
    msa: str  # none | signed | outdated
    msa_template_id: uuid.UUID | None
    blockers: list[Blocker] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.blockers


def readiness(db: Session, expert_id: uuid.UUID) -> Readiness:
    offer = db.scalar(select(Offer).where(Offer.expert_id == expert_id).order_by(Offer.created_at.desc()).limit(1))
    accepted = db.scalar(select(Offer.id).where(Offer.expert_id == expert_id, Offer.status == "accepted").limit(1))
    offer_state = "accepted" if accepted else (offer.status if offer else "none")
    if offer and offer.status == "sent" and offer.expires_at and offer.expires_at < clock.now():
        offer_state = "expired"

    idv = db.scalar(
        select(IdentityVerification).where(IdentityVerification.expert_id == expert_id).order_by(IdentityVerification.created_at.desc()).limit(1)
    )
    id_state = idv.status if idv else "none"
    if idv and idv.status == "verified" and idv.valid_until and idv.valid_until < clock.now():
        id_state = "expired"

    current = current_msa(db)
    signed_current = current and db.scalar(
        select(SignedContract.id).where(SignedContract.expert_id == expert_id, SignedContract.template_id == current.id)
    )
    signed_any = db.scalar(select(SignedContract.id).where(SignedContract.expert_id == expert_id).limit(1))
    msa_state = "signed" if signed_current else ("outdated" if signed_any else "none")

    blockers = []
    if offer_state != "accepted":
        blockers.append(Blocker("offer_not_accepted", {
            "none": "No offer has been sent yet", "sent": "Offer sent, waiting for the expert to accept",
            "declined": "The expert declined the offer", "expired": "The offer expired", "withdrawn": "The offer was withdrawn",
        }[offer_state]))
    if id_state != "verified":
        blockers.append(Blocker("identity_not_verified", {
            "none": "Identity document not submitted", "pending": "Identity document waiting for ops review",
            # Never the review's reason: blockers reach project ops (ranked matches, team lists, staffing). The expert
            # and the talent-pool owner read the reason from the identity review itself (Readiness.identity_reason).
            "rejected": "Identity document rejected; a new document is needed", "expired": "Identity verification expired",
        }[id_state]))
    if msa_state != "signed":
        blockers.append(Blocker("msa_not_signed", "MSA not signed" if msa_state == "none" else "A newer MSA version needs signing"))
    return Readiness(offer_state, offer.id if offer else None, id_state, idv.reason if idv else None, msa_state,
                     current.id if current else None, blockers)


# --- Offers ---------------------------------------------------------------------------------------

def send_offer(db: Session, expert_id: uuid.UUID, application_id: uuid.UUID | None, rate: Decimal | None,
               currency: str, terms: str, expires_in_days: int, actor: User) -> Offer:
    expert = db.get(ExpertProfile, expert_id)
    if expert is None:
        raise not_found("Expert")
    if db.scalar(select(Offer.id).where(Offer.expert_id == expert_id, Offer.status.in_(["sent", "accepted"]))):
        raise conflict("offer_exists", "This expert already has an open or accepted offer")
    offer = Offer(expert_id=expert_id, application_id=application_id, rate=rate, currency=currency.upper(), terms=terms,
                  expires_at=clock.now() + timedelta(days=expires_in_days), created_by=actor.id)
    db.add(offer)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="offer", entity_id=offer.id, expert_id=expert_id, action="offer_sent", to_state="sent")
    notify(db, expert.user_id, "offer", "You have an offer", "Review and accept it to continue onboarding.", "/expert/onboarding")
    return offer


def respond_offer(db: Session, expert: ExpertProfile, offer_id: uuid.UUID, accept: bool, actor: User) -> Offer:
    offer = get_locked(db, Offer, offer_id)
    if offer is None or offer.expert_id != expert.id:
        raise not_found("Offer")
    if offer.status == "sent" and offer.expires_at and offer.expires_at < clock.now():
        offer.status = "expired"
        raise conflict("offer_expired", "This offer has expired. Contact the team for a new one.")
    target = "accepted" if accept else "declined"
    OFFER.assert_can(offer.status, target)
    offer.status, offer.responded_at = target, clock.now()
    audit.record(db, actor_id=actor.id, entity_type="offer", entity_id=offer.id, expert_id=expert.id, action=f"offer_{target}", from_state="sent", to_state=target)
    from app.modules.access.resolve import offer_project

    notify_ops(db, "offer_response", f"Offer {target}: {expert.full_name}", "", f"/ops/experts/{expert.id}",
               project_id=offer_project(db, offer))
    return offer


def withdraw_offer(db: Session, offer_id: uuid.UUID, reason: str, actor: User) -> Offer:
    # The offer lock, re-read under it: the expert may have accepted while the caller waited (e.g. for the job lock),
    # and the transition is checked against that state, not a copy loaded earlier in the request.
    offer = get_locked(db, Offer, offer_id)
    if offer is None:
        raise not_found("Offer")
    OFFER.assert_can(offer.status, "withdrawn")
    offer.status = "withdrawn"
    audit.record(db, actor_id=actor.id, entity_type="offer", entity_id=offer.id, expert_id=offer.expert_id, action="offer_withdrawn", reason=reason, to_state="withdrawn")
    return offer


# --- Identity (manual review) ---------------------------------------------------------------------

def submit_identity(db: Session, expert: ExpertProfile, filename: str, data: bytes, document_type: str, actor: User) -> IdentityVerification:
    latest = db.scalar(select(IdentityVerification).where(IdentityVerification.expert_id == expert.id).order_by(IdentityVerification.created_at.desc()).limit(1))
    if latest and latest.status == "pending":
        raise conflict("identity_pending", "Your document is already waiting for review")
    if latest and latest.status == "verified" and (latest.valid_until is None or latest.valid_until > clock.now()):
        raise conflict("identity_verified", "Your identity is already verified")
    if len(data) > 10 * 1024 * 1024:
        raise DomainError("file_too_large", "Files must be under 10 MB", 413)
    content_type = next((ct for magic, ct in ALLOWED_ID_TYPES.items() if data.startswith(magic)), None)
    if content_type is None:
        raise DomainError("unsupported_file", "Upload a PDF, PNG or JPEG", 415)
    doc_id = uuid.uuid4()
    key = f"experts/{expert.id}/identity/{doc_id}"  # restricted prefix: ops-only access
    get_storage().put(key, data, content_type)
    doc = ExpertDocument(id=doc_id, expert_id=expert.id, kind="id_document", filename=filename[:255], content_type=content_type,
                         storage_key=key, sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data), processing_status="succeeded")
    db.add(doc)
    db.flush()
    check_document_signals(db, doc)
    idv = IdentityVerification(expert_id=expert.id, document_id=doc.id, document_type=document_type, provider="manual")
    db.add(idv)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="identity", entity_id=idv.id, expert_id=expert.id, action="identity_submitted", to_state="pending")
    notify_ops(db, "identity_review", f"ID to review: {expert.full_name}", "", "/ops/onboarding", project_id=None)
    return idv


def review_identity(db: Session, idv_id: uuid.UUID, verify: bool, reason: str | None, actor: User) -> IdentityVerification:
    idv = get_locked(db, IdentityVerification, idv_id)
    if idv is None:
        raise not_found("Identity verification")
    target = "verified" if verify else "rejected"
    IDENTITY.assert_can(idv.status, target)
    if not verify and not (reason and reason.strip()):
        raise DomainError("reason_required", "Tell the expert why the document was rejected", 422)
    idv.status, idv.reason, idv.reviewed_by, idv.decided_at = target, reason, actor.id, clock.now()
    idv.valid_until = clock.now() + ID_VALIDITY if verify else None
    audit.record(db, actor_id=actor.id, entity_type="identity", entity_id=idv.id, expert_id=idv.expert_id, action=f"identity_{target}",
                 from_state="pending", to_state=target, reason=reason)
    expert = db.get(ExpertProfile, idv.expert_id)
    notify(db, expert.user_id, "identity", "Identity verified" if verify else "Identity document rejected",
           "" if verify else f"Reason: {reason}. Please upload a new document.", "/expert/onboarding")
    return idv


# --- MSA ------------------------------------------------------------------------------------------

def current_msa(db: Session) -> ContractTemplate | None:
    return db.scalar(select(ContractTemplate).where(ContractTemplate.kind == "msa", ContractTemplate.is_current.is_(True)))


def publish_msa(db: Session, name: str, body: str, actor: User) -> ContractTemplate:
    last = db.scalar(select(ContractTemplate).where(ContractTemplate.kind == "msa").order_by(ContractTemplate.version.desc()).limit(1))
    for t in db.scalars(select(ContractTemplate).where(ContractTemplate.is_current.is_(True))):
        t.is_current = False
    t = ContractTemplate(kind="msa", name=name, version=(last.version + 1) if last else 1, body=body,
                         sha256=hashlib.sha256(body.encode()).hexdigest(), is_current=True)
    db.add(t)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="contract_template", entity_id=t.id, action="msa_published", meta={"version": t.version})
    return t


CONSENT_TEXT = "I have read and agree to the Master Services Agreement shown above, and I intend my typed name to be my electronic signature."


def sign_msa(db: Session, expert: ExpertProfile, template_id: uuid.UUID, typed_name: str, consent: bool,
             ip: str | None, user_agent: str | None, actor: User) -> SignedContract:
    t = db.get(ContractTemplate, template_id)
    if t is None or not t.is_current:
        raise conflict("msa_outdated", "This agreement version is no longer current. Reload the page to see the latest.")
    if not consent:
        raise DomainError("consent_required", "Tick the box to confirm you agree", 422)
    if " ".join(typed_name.lower().split()) != " ".join(expert.full_name.lower().split()):
        raise DomainError("name_mismatch", f"Type your full name exactly as on your profile ({expert.full_name})", 422)
    if db.scalar(select(SignedContract.id).where(SignedContract.expert_id == expert.id, SignedContract.template_id == t.id)):
        raise conflict("already_signed", "You have already signed this agreement")
    sc = SignedContract(expert_id=expert.id, template_id=t.id, template_sha256=t.sha256, typed_name=typed_name.strip(),
                        consent_text=CONSENT_TEXT, signed_at=clock.now(), ip_address=ip, user_agent=(user_agent or "")[:400])
    db.add(sc)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="contract", entity_id=sc.id, expert_id=expert.id, action="msa_signed",
                 meta={"template_version": t.version, "sha256": t.sha256})
    notify_ops(db, "msa_signed", f"MSA signed: {expert.full_name}", "", f"/ops/experts/{expert.id}", project_id=None)
    return sc


def ensure_ops_can_view_identity(user: User) -> None:
    if not user.has_role("ops", "admin"):
        raise forbidden("Identity documents are restricted to operations staff")
