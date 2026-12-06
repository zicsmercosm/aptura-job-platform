"""CV upload validation, text extraction and the asynchronous parse/index handlers."""
import hashlib
import io
import re
from datetime import date

import docx
import pymupdf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import DomainError
from app.integrations.ai import get_embedder, get_llm
from app.integrations.storage import get_storage
from app.modules.ai_usage import service as ai_usage
from app.modules.experts.models import CvExtraction, ExpertDocument, ExpertEmbedding, ExpertProfile, Skill

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_PAGES = 20


def sniff_cv_type(data: bytes, filename: str) -> str:
    if data[:5] == b"%PDF-":
        return PDF
    if data[:2] == b"PK" and filename.lower().endswith(".docx"):
        return DOCX
    raise DomainError("unsupported_file", "Upload a PDF or Word (.docx) file", 415)


def extract_text(data: bytes, content_type: str) -> str:
    if content_type == PDF:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.page_count > MAX_PAGES:
                raise ValueError(f"CV has more than {MAX_PAGES} pages")
            return "\n".join(page.get_text() for page in doc)
    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n".join(parts)


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9+#]+", " ", s.lower()).split())


def evidence_supported(evidence: str, text_norm: str) -> bool:
    """True only if the whole quote, normalised the same way as the CV text, appears in the CV.

    Normalisation (lower case, punctuation and whitespace collapsed) absorbs PDF line breaks and hyphenation
    differences, but a quote whose opening matches and whose remainder was invented is rejected."""
    ev = _norm(evidence)
    return bool(ev) and ev in text_norm


def keyword_extract(db: Session, text: str) -> dict:
    """Deterministic fallback when no AI extraction is available: catalogue skills found in the text,
    each with the sentence it appears in. No summary, seniority or analysis is invented."""
    skills = []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for skill in db.scalars(select(Skill)):
        for term in [skill.name, *skill.aliases]:
            pattern = re.compile(rf"(?<![a-z0-9]){re.escape(term.lower())}(?![a-z0-9])")
            hit = next((ln for ln in lines if pattern.search(ln.lower())), None)
            if hit:
                skills.append({"name": skill.name, "evidence": hit[:200]})
                break
    return {"headline": None, "summary": None, "years_experience": None, "skills": skills, "domains": [], "education": [], "employment": []}


def normalise_skill(db: Session, name: str) -> Skill:
    key = name.strip().lower()
    for s in db.scalars(select(Skill)):
        if s.name.lower() == key or key in (a.lower() for a in s.aliases):
            return s
    s = Skill(name=name.strip(), aliases=[])
    db.add(s)
    db.flush()
    return s


_YM = re.compile(r"^\s*(\d{4})(?:-(\d{1,2}))?\s*$")


def _month_index(value: str | None, today: date, end: bool) -> int | None:
    if value is None:
        return None
    if value.strip().lower() in {"present", "current", "now", "today"}:
        return today.year * 12 + today.month - 1 if end else None
    m = _YM.match(value)
    if not m:
        return None
    month = int(m.group(2)) if m.group(2) else 1
    if not 1 <= month <= 12:
        return None
    return int(m.group(1)) * 12 + month - 1


def years_from_employment(employment: list[dict], today: date | None = None) -> int | None:
    """Whole years covered by the extracted employment dates, overlaps merged. None if any role's dates are unusable,
    so a partial history never produces a confident-looking number. Year-only dates count from January."""
    today = today or clock.now().date()
    now = today.year * 12 + today.month - 1
    spans = []
    for job in employment or []:
        start, end = _month_index(job.get("start"), today, False), _month_index(job.get("end"), today, True)
        if start is None or end is None or end < start:
            return None
        if start > now:  # a role that has not started yet adds no experience
            continue
        spans.append((start, min(end, now)))  # never count time after the reference date
    if not spans:
        return None
    total, cur_s, cur_e = 0, None, None
    for s_, e_ in sorted(spans):
        if cur_e is None or s_ > cur_e:
            total += (cur_e - cur_s) if cur_e is not None else 0
            cur_s, cur_e = s_, e_
        else:
            cur_e = max(cur_e, e_)
    total += cur_e - cur_s
    return total // 12


def finalize_profile(profile: dict, text_norm: str, today: date | None = None) -> dict:
    """Post-process a model profile the same way everywhere (app and eval): drop items whose evidence is not in the
    document, and derive years from the extracted employment dates when the model left it empty."""
    profile = dict(profile)
    profile["skills"] = [s for s in profile["skills"] if evidence_supported(s["evidence"], text_norm)]
    profile["domains"] = [d for d in profile["domains"] if evidence_supported(d["evidence"], text_norm)]
    if profile.get("years_experience") is None:
        derived = years_from_employment(profile.get("employment") or [], today)
        if derived is not None:
            profile["years_experience"] = derived
            profile["years_experience_source"] = "employment_dates"
    return profile


def process_cv(db: Session, document_id: str, generation: int) -> None:
    """Worker handler for 'cv.uploaded'. Idempotent per (document, generation)."""
    doc = db.get(ExpertDocument, document_id)
    if doc is None or doc.processing_generation != generation:
        return  # superseded by a newer upload or retry
    if db.scalar(select(CvExtraction.id).where(CvExtraction.document_id == doc.id, CvExtraction.generation == generation)):
        return
    doc.processing_status = "processing"
    data = get_storage().get(doc.storage_key)
    try:
        text = extract_text(data, doc.content_type)
    except Exception as exc:  # corrupt or oversized file: not retryable
        doc.processing_status = "failed"
        doc.processing_error = f"Could not read the file: {exc}"
        return
    if len(text.strip()) < 50:
        doc.processing_status = "manual_required"
        doc.processing_error = "Little or no text found (scanned CV?). Please complete your profile manually."
        db.add(CvExtraction(document_id=doc.id, generation=generation, source="keyword", extracted_text=text, profile=keyword_extract(db, text)))
        return

    result = get_llm().extract_cv(text)  # provider errors propagate -> retried by the worker
    text_norm = _norm(text)
    if result is None:
        db.add(CvExtraction(document_id=doc.id, generation=generation, source="keyword", extracted_text=text, profile=keyword_extract(db, text)))
        doc.processing_status = "manual_required"
        doc.processing_error = None
        return

    if result.source == "ai":
        ai_usage.record(db, "cv_parser", result.prompt_version, result.model_id, result.usage, subject_type="document", subject_id=doc.id)
    profile = finalize_profile(result.output.profile.model_dump(), text_norm)
    db.add(
        CvExtraction(
            document_id=doc.id,
            generation=generation,
            source=result.source,
            model_id=result.model_id,
            prompt_version=result.prompt_version,
            extracted_text=text,
            profile=profile,
            analysis=result.output.analysis.model_dump(),
            usage=result.usage,
        )
    )
    doc.processing_status = "succeeded"
    doc.processing_error = None


def professional_text(profile: ExpertProfile) -> str:
    """Matching input: professional content only. No name, contact details or personal attributes."""
    parts = [profile.headline or "", profile.summary or ""]
    parts += [s.skill.name for s in profile.skills]
    parts += [d.domain for d in profile.domains]
    parts += [f"{e.get('title', '')} {e.get('summary', '') or ''}" for e in profile.employment or []]
    parts += [e.get("degree", "") for e in profile.education or []]
    return "\n".join(p for p in parts if p)


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def embed_profile(db: Session, expert_id: str, profile_version: int) -> None:
    """Worker handler for 'profile.confirmed'. Stale versions never overwrite newer ones.

    Vectors are stored per embedding space (provider, model, dimensions); switching EMBEDDING_PROVIDER or
    EMBEDDING_MODEL writes new rows in a new space instead of overwriting or mixing with the old ones."""
    profile = db.get(ExpertProfile, expert_id)
    if profile is None or profile.profile_version != profile_version:
        return
    embedder = get_embedder()
    text = professional_text(profile)
    digest = content_hash(text)
    row = db.scalar(
        select(ExpertEmbedding).where(ExpertEmbedding.expert_id == profile.id, ExpertEmbedding.model_id == embedder.space_id)
    )
    if row and row.content_hash == digest and row.profile_version >= profile_version:
        return
    vector = embedder.embed(text)
    if row is None:
        db.add(ExpertEmbedding(expert_id=profile.id, model_id=embedder.space_id, profile_version=profile_version, content_hash=digest, embedding=vector))
    else:
        row.embedding, row.content_hash, row.profile_version = vector, digest, profile_version
