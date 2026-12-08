import uuid
from datetime import datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin

EMBEDDING_DIM = 1024


class ExpertProfile(IdMixin, TimestampMixin, Base):
    """The durable, reusable expert record. Personal details are entered once and reused for every job."""

    __tablename__ = "expert_profiles"
    # Declared so autogenerate matches migration 0001 (otherwise `alembic revision --autogenerate` drops it).
    __table_args__ = (Index("ix_expert_profiles_search_tsv", "search_tsv", postgresql_using="gin"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(40))
    country: Mapped[str | None] = mapped_column(String(80))
    timezone: Mapped[str | None] = mapped_column(String(64))
    linkedin_url: Mapped[str | None] = mapped_column(String(300))
    headline: Mapped[str | None] = mapped_column(String(200))
    summary: Mapped[str | None] = mapped_column(Text)
    years_experience: Mapped[int | None] = mapped_column(Integer)
    hourly_rate_expectation: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    weekly_availability_hours: Mapped[int | None] = mapped_column(Integer)
    education: Mapped[list] = mapped_column(JSONB, default=list)
    employment: Mapped[list] = mapped_column(JSONB, default=list)
    profile_version: Mapped[int] = mapped_column(Integer, default=0)
    profile_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    search_tsv: Mapped[str | None] = mapped_column(TSVECTOR)

    skills: Mapped[list["ExpertSkill"]] = relationship(lazy="selectin", cascade="all, delete-orphan")
    domains: Mapped[list["ExpertDomain"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class Skill(IdMixin, Base):
    __tablename__ = "skills"
    name: Mapped[str] = mapped_column(String(100), unique=True)
    aliases: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    category: Mapped[str | None] = mapped_column(String(64))


class ExpertSkill(IdMixin, Base):
    __tablename__ = "expert_skills"
    __table_args__ = (UniqueConstraint("expert_id", "skill_id"),)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id"))
    evidence: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(32), default="cv")  # cv | expert | ops
    skill: Mapped[Skill] = relationship(lazy="joined")


class ExpertDomain(IdMixin, Base):
    __tablename__ = "expert_domains"
    __table_args__ = (UniqueConstraint("expert_id", "domain"),)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    domain: Mapped[str] = mapped_column(String(100))
    evidence: Mapped[str | None] = mapped_column(Text)


class ExpertDocument(IdMixin, TimestampMixin, Base):
    __tablename__ = "expert_documents"
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # cv | id_document
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    storage_key: Mapped[str] = mapped_column(String(400))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    # queued | processing | succeeded | manual_required | failed
    processing_status: Mapped[str] = mapped_column(String(32), default="queued")
    processing_generation: Mapped[int] = mapped_column(Integer, default=1)
    processing_error: Mapped[str | None] = mapped_column(Text)


class CvExtraction(IdMixin, TimestampMixin, Base):
    """Immutable output of one processing run. Human corrections live on the profile, not here."""

    __tablename__ = "cv_extractions"
    __table_args__ = (UniqueConstraint("document_id", "generation"),)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_documents.id", ondelete="CASCADE"), index=True)
    generation: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(32))  # ai | fixture | keyword
    model_id: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str | None] = mapped_column(String(32))
    extracted_text: Mapped[str] = mapped_column(Text, default="")
    profile: Mapped[dict] = mapped_column(JSONB, default=dict)
    analysis: Mapped[dict | None] = mapped_column(JSONB)
    usage: Mapped[dict] = mapped_column(JSONB, default=dict)


class ExpertEmbedding(IdMixin, TimestampMixin, Base):
    __tablename__ = "expert_embeddings"
    __table_args__ = (UniqueConstraint("expert_id", "model_id"),)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"))
    model_id: Mapped[str] = mapped_column(String(120))
    profile_version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))


class ExpertNote(IdMixin, TimestampMixin, Base):
    __tablename__ = "expert_notes"
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    # Project the note was written for: only ops managing that project (or the talent-pool owner) read it.
    # None: a general talent-pool note.
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)


class IntegritySignal(IdMixin, TimestampMixin, Base):
    """A review signal, never an automatic fraud verdict."""

    __tablename__ = "integrity_signals"
    __table_args__ = (UniqueConstraint("expert_id", "kind", "related_expert_id"),)
    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(64))  # duplicate_cv | duplicate_phone | duplicate_id_document | similar_email
    related_expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("expert_profiles.id", ondelete="CASCADE"))
    details: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | dismissed | confirmed
