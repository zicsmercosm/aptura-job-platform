"""Duplicate-account review signals. Equal hashes or similar emails are prompts for review, not proof."""
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models import User
from app.modules.experts.models import ExpertDocument, ExpertProfile, IntegritySignal


def _email_fingerprint(email: str) -> str:
    local, _, domain = email.lower().partition("@")
    local = local.split("+", 1)[0].replace(".", "")
    return f"{local}@{domain}"


def _add_pair(db: Session, a: ExpertProfile, b_id, kind: str, details: str) -> None:
    for x, y in ((a.id, b_id), (b_id, a.id)):
        exists = db.scalar(
            select(IntegritySignal.id).where(
                IntegritySignal.expert_id == x, IntegritySignal.kind == kind, IntegritySignal.related_expert_id == y
            )
        )
        if not exists:
            db.add(IntegritySignal(expert_id=x, related_expert_id=y, kind=kind, details=details))


def check_email_signals(db: Session, profile: ExpertProfile, email: str) -> None:
    fp = _email_fingerprint(email)
    rows = db.execute(
        select(ExpertProfile.id, User.email).join(User, User.id == ExpertProfile.user_id).where(ExpertProfile.id != profile.id)
    ).all()
    for other_id, other_email in rows:
        if _email_fingerprint(other_email) == fp:
            _add_pair(db, profile, other_id, "similar_email", "Email addresses differ only by dots or a +tag")


def check_document_signals(db: Session, doc: ExpertDocument) -> None:
    others = db.scalars(
        select(ExpertDocument).where(
            ExpertDocument.sha256 == doc.sha256, ExpertDocument.expert_id != doc.expert_id, ExpertDocument.kind == doc.kind
        )
    ).all()
    profile = db.get(ExpertProfile, doc.expert_id)
    for o in others:
        kind = "duplicate_cv" if doc.kind == "cv" else "duplicate_id_document"
        _add_pair(db, profile, o.expert_id, kind, f"Identical {doc.kind.replace('_', ' ')} file uploaded by another account")


def check_phone_signals(db: Session, profile: ExpertProfile) -> None:
    if not profile.phone:
        return
    digits = re.sub(r"\D", "", profile.phone)[-9:]
    if len(digits) < 7:
        return
    for other in db.scalars(select(ExpertProfile).where(ExpertProfile.id != profile.id, ExpertProfile.phone.is_not(None))):
        if re.sub(r"\D", "", other.phone or "")[-9:] == digits:
            _add_pair(db, profile, other.id, "duplicate_phone", "Same phone number on another account")
