"""Password hashing, server-side sessions and role checks.

Every protected endpoint derives the actor from the session cookie; roles are re-read from
the database on each request, so revoking a role or session takes effect immediately."""
import hashlib
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import DomainError, forbidden
from app.modules.auth.models import AuthSession, User

SESSION_COOKIE = "es_session"
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(
        AuthSession(
            token_hash=_token_hash(token),
            user_id=user.id,
            expires_at=clock.now() + timedelta(hours=get_settings().session_ttl_hours),
        )
    )
    return token


def revoke_session(db: Session, token: str | None) -> None:
    if not token:
        return
    s = db.scalar(select(AuthSession).where(AuthSession.token_hash == _token_hash(token)))
    if s and s.revoked_at is None:
        s.revoked_at = clock.now()


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    s = db.scalar(select(AuthSession).where(AuthSession.token_hash == _token_hash(token)))
    if s is None or s.revoked_at is not None or s.expires_at <= clock.now():
        return None
    return db.get(User, s.user_id)


def current_user(user: User | None = Depends(optional_user)) -> User:
    if user is None:
        raise DomainError("unauthenticated", "Please sign in", 401)
    return user


def require_roles(*roles: str):
    def _dep(user: User = Depends(current_user)) -> User:
        if not user.has_role(*roles):
            raise forbidden()
        return user

    return _dep


require_ops = require_roles("ops", "admin")
require_expert = require_roles("expert")
