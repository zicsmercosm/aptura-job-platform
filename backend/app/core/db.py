"""Database engine, session factory and declarative base."""
import uuid
from collections.abc import Iterator
from datetime import datetime

from sqlalchemy import DateTime, create_engine, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.core.config import get_settings

engine = create_engine(get_settings().database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class IdMixin:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, committed by the service layer."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_locked(db: Session, model, ident, key_share_ok: bool = False):
    """SELECT ... FOR UPDATE on the row only (joined eager loads can't be locked), then load it.
    key_share_ok: FOR NO KEY UPDATE instead. It still excludes every other writer of the row (and FOR UPDATE), but not
    the FOR KEY SHARE a foreign-key insert takes on it, so a holder can wait for a lock whose owner inserts child rows."""
    from sqlalchemy import select

    db.execute(select(model.id).where(model.id == ident).with_for_update(key_share=key_share_ok))
    # populate_existing: if the row was already in the identity map (e.g. joined-loaded earlier in this request),
    # overwrite it with the committed state read under the lock instead of returning the stale cached copy.
    obj = db.get(model, ident, populate_existing=True)
    if obj is not None and obj not in db.dirty and obj not in db.new:
        # populate_existing refreshes columns and eager loads only; expire so lazily loaded collections (e.g. a job's
        # interview links) are also re-read under the lock on next access. An object with unflushed changes in this
        # transaction is kept as is (it is already locked, and expiring it would drop those changes).
        db.expire(obj)
    return obj
