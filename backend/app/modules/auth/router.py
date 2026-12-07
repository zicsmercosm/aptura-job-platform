import uuid

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import DomainError
from app.core.security import (
    SESSION_COOKIE,
    create_session,
    current_user,
    hash_password,
    revoke_session,
    verify_password,
)
from app.modules.audit import service as audit
from app.modules.auth.models import User, UserRole
from app.modules.experts.models import ExpertProfile

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=200)
    # Notices the sign-up form showed, as "kind:version" (e.g. "privacy_notice:2026-12-trial-3"; a bare kind is
    # accepted for older clients). Recorded as information given, not consent.
    acknowledged_notices: list[str] = Field(default_factory=list, max_length=5)
    ref: str | None = Field(None, max_length=64)  # campaign/referral/agency link code, for sign-up attribution


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    roles: list[str]
    expert_id: uuid.UUID | None


def normalise_email(email: str) -> str:
    return email.strip().lower()


def _me(db: Session, user: User) -> MeOut:
    expert_id = db.scalar(select(ExpertProfile.id).where(ExpertProfile.user_id == user.id))
    return MeOut(id=user.id, email=user.email, full_name=user.full_name, roles=user.role_names, expert_id=expert_id)


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        max_age=s.session_ttl_hours * 3600,
        path="/",
    )


@router.post("/register", response_model=MeOut, status_code=201)
def register(body: RegisterIn, response: Response, db: Session = Depends(get_db)):
    """Public sign-up only ever grants the expert role."""
    from app.modules.compliance.notices import NOTICES

    for item in body.acknowledged_notices:
        kind, _, version = item.partition(":")
        if kind in NOTICES and version and version != NOTICES[kind]["version"]:
            raise DomainError("notice_changed", "A notice was updated while you were signing up. Please read it again.", 409)
    email = normalise_email(body.email)
    if db.scalar(select(User).where(User.email == email)):
        raise DomainError("email_taken", "An account with this email already exists. Try signing in.", 409)
    user = User(email=email, password_hash=hash_password(body.password), full_name=body.full_name.strip())
    user.roles.append(UserRole(role="expert"))
    db.add(user)
    db.flush()
    profile = ExpertProfile(user_id=user.id, full_name=user.full_name)
    db.add(profile)
    db.flush()
    audit.record(db, actor_id=user.id, entity_type="expert", entity_id=profile.id, expert_id=profile.id, action="registered")
    from app.modules.experts.integrity import check_email_signals

    check_email_signals(db, profile, email)
    from app.modules.sourcing.service import attribute_signup

    attribute_signup(db, profile, body.ref)
    from app.modules.compliance.service import acknowledge_notice

    for item in dict.fromkeys(body.acknowledged_notices):
        kind = item.partition(":")[0]
        if kind in NOTICES:
            acknowledge_notice(db, user, kind)
    token = create_session(db, user)
    db.commit()
    _set_cookie(response, token)
    return _me(db, user)


@router.post("/login", response_model=MeOut)
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == normalise_email(body.email)))
    if user is None or not verify_password(user.password_hash, body.password):
        raise DomainError("invalid_credentials", "Email or password is incorrect", 401)
    token = create_session(db, user)
    db.commit()
    _set_cookie(response, token)
    return _me(db, user)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    revoke_session(db, request.cookies.get(SESSION_COOKIE))
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _me(db, user)
