import hashlib
import uuid

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.errors import DomainError, not_found
from app.integrations.storage import get_storage
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts import cv as cv_mod
from app.modules.experts.integrity import check_document_signals, check_phone_signals
from app.modules.experts.models import CvExtraction, ExpertDocument, ExpertDomain, ExpertProfile, ExpertSkill
from app.modules.experts.schemas import DocumentOut, ExtractionOut, ProfileIn, ProfileOut, EvidencedOut
from app.modules.outbox.service import enqueue

SOURCE_LABELS = {
    "ai": "AI extraction",
    "fixture": "Demo AI (fixture) - pre-checked extraction for a synthetic CV",
    "keyword": "Keyword match (no AI) - please complete your profile",
}


def profile_for_user(db: Session, user: User) -> ExpertProfile:
    p = db.scalar(select(ExpertProfile).where(ExpertProfile.user_id == user.id))
    if p is None:
        raise DomainError("not_an_expert", "This account has no expert profile", 403)
    return p


def latest_document(db: Session, expert_id: uuid.UUID, kind: str = "cv") -> ExpertDocument | None:
    return db.scalar(
        select(ExpertDocument)
        .where(ExpertDocument.expert_id == expert_id, ExpertDocument.kind == kind)
        .order_by(ExpertDocument.created_at.desc())
        .limit(1)
    )


def latest_extraction(db: Session, doc: ExpertDocument | None) -> CvExtraction | None:
    if doc is None:
        return None
    return db.scalar(
        select(CvExtraction).where(CvExtraction.document_id == doc.id).order_by(CvExtraction.generation.desc()).limit(1)
    )


def to_document_out(doc: ExpertDocument | None) -> DocumentOut | None:
    return DocumentOut.model_validate(doc, from_attributes=True) if doc else None


def to_extraction_out(ex: CvExtraction | None, include_analysis: bool) -> ExtractionOut | None:
    if ex is None:
        return None
    return ExtractionOut(
        source=ex.source,
        source_label=SOURCE_LABELS.get(ex.source, ex.source),
        model_id=ex.model_id,
        profile=ex.profile,
        analysis=ex.analysis if include_analysis else None,
        created_at=ex.created_at,
    )


def to_profile_out(db: Session, p: ExpertProfile, include_analysis: bool = False) -> ProfileOut:
    email = db.scalar(select(User.email).where(User.id == p.user_id))
    doc = latest_document(db, p.id)
    return ProfileOut(
        id=p.id,
        email=email,
        full_name=p.full_name,
        phone=p.phone,
        country=p.country,
        timezone=p.timezone,
        linkedin_url=p.linkedin_url,
        headline=p.headline,
        summary=p.summary,
        years_experience=p.years_experience,
        hourly_rate_expectation=p.hourly_rate_expectation,
        weekly_availability_hours=p.weekly_availability_hours,
        skills=[EvidencedOut(name=s.skill.name, evidence=s.evidence, source=s.source) for s in p.skills],
        domains=[EvidencedOut(name=d.domain, evidence=d.evidence) for d in p.domains],
        education=p.education or [],
        employment=p.employment or [],
        profile_version=p.profile_version,
        profile_confirmed_at=p.profile_confirmed_at,
        cv=to_document_out(doc),
        extraction=to_extraction_out(latest_extraction(db, doc), include_analysis),
    )


def upload_cv(db: Session, profile: ExpertProfile, actor: User, filename: str, data: bytes) -> ExpertDocument:
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise DomainError("file_too_large", f"Files must be under {get_settings().max_upload_mb} MB", 413)
    content_type = cv_mod.sniff_cv_type(data, filename)
    sha = hashlib.sha256(data).hexdigest()
    doc_id = uuid.uuid4()
    key = f"experts/{profile.id}/cv/{doc_id}"
    get_storage().put(key, data, content_type)
    doc = ExpertDocument(
        id=doc_id,
        expert_id=profile.id,
        kind="cv",
        filename=filename[:255],
        content_type=content_type,
        storage_key=key,
        sha256=sha,
        size_bytes=len(data),
    )
    db.add(doc)
    db.flush()
    check_document_signals(db, doc)
    enqueue(db, "cv.uploaded", {"document_id": str(doc.id), "generation": 1}, f"cv:{doc.id}:1")
    audit.record(db, actor_id=actor.id, entity_type="document", entity_id=doc.id, expert_id=profile.id, action="cv_uploaded")
    return doc


def retry_cv(db: Session, doc: ExpertDocument, actor: User) -> None:
    if doc.processing_status not in ("failed", "manual_required"):
        raise DomainError("not_retryable", "This CV is not in a failed state", 409)
    doc.processing_generation += 1
    doc.processing_status = "queued"
    doc.processing_error = None
    enqueue(db, "cv.uploaded", {"document_id": str(doc.id), "generation": doc.processing_generation}, f"cv:{doc.id}:{doc.processing_generation}")
    audit.record(db, actor_id=actor.id, entity_type="document", entity_id=doc.id, expert_id=doc.expert_id, action="cv_retry")


def save_profile(db: Session, p: ExpertProfile, body: ProfileIn, actor: User) -> ExpertProfile:
    # Take the expert row before changing anything (FOR NO KEY UPDATE), so an assignment's eligibility check, which
    # share-locks this row, sees either the whole old profile or the whole new one, never a mix.
    db.execute(select(ExpertProfile.id).where(ExpertProfile.id == p.id).with_for_update(key_share=True))
    db.refresh(p)
    p.full_name = body.full_name.strip()
    for field in ("phone", "country", "timezone", "headline", "summary", "years_experience", "hourly_rate_expectation", "weekly_availability_hours"):
        setattr(p, field, getattr(body, field))
    p.linkedin_url = str(body.linkedin_url) if body.linkedin_url else None
    p.education = [e.model_dump() for e in body.education]
    p.employment = [e.model_dump() for e in body.employment]

    existing = {s.skill_id: s for s in p.skills}
    keep: dict[uuid.UUID, ExpertSkill] = {}
    for item in body.skills:
        skill = cv_mod.normalise_skill(db, item.name)
        if skill.id in keep:
            continue
        row = existing.get(skill.id) or ExpertSkill(skill_id=skill.id, skill=skill)
        row.evidence = item.evidence
        row.source = "cv" if item.evidence else "expert"
        keep[skill.id] = row
    p.skills = list(keep.values())

    # Reuse existing rows: replacing them with new objects inserts before deleting and trips the
    # (expert_id, domain) unique constraint when a profile is re-saved with the same domain.
    existing_domains = {d.domain: d for d in p.domains}
    domains: dict[str, ExpertDomain] = {}
    for item in body.domains:
        key = item.name.strip()
        if key.lower() not in {k.lower() for k in domains}:
            row = existing_domains.get(key) or ExpertDomain(domain=key)
            row.evidence = item.evidence
            domains[key] = row
    p.domains = list(domains.values())

    p.profile_version += 1
    p.profile_confirmed_at = clock.now()
    db.flush()
    db.execute(
        text("UPDATE expert_profiles SET search_tsv = to_tsvector('english', :doc) WHERE id = :id"),
        {"doc": cv_mod.professional_text(p), "id": p.id},
    )
    check_phone_signals(db, p)
    enqueue(db, "profile.confirmed", {"expert_id": str(p.id), "profile_version": p.profile_version}, f"profile:{p.id}:{p.profile_version}")
    audit.record(
        db, actor_id=actor.id, entity_type="expert", entity_id=p.id, expert_id=p.id, action="profile_confirmed",
        meta={"profile_version": p.profile_version, "skills": len(p.skills)},
    )
    return p


def get_document(db: Session, doc_id: uuid.UUID) -> ExpertDocument:
    doc = db.get(ExpertDocument, doc_id)
    if doc is None:
        raise not_found("Document")
    return doc


def count_profiles(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(ExpertProfile)) or 0
