import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, field_validator, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db, get_locked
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
    timezone: str | None = None  # the account's display time zone (Settings); None means the browser's own


def normalise_email(email: str) -> str:
    return email.strip().lower()


def _me(db: Session, user: User) -> MeOut:
    expert_id = db.scalar(select(ExpertProfile.id).where(ExpertProfile.user_id == user.id))
    return MeOut(id=user.id, email=user.email, full_name=user.full_name, roles=user.role_names, expert_id=expert_id,
                 timezone=(user.preferences or {}).get("timezone"))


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
    uid = db.scalar(select(User.id).where(User.email == normalise_email(body.email)))
    # Locked so a password change can't commit between checking the old hash and creating the session.
    user = get_locked(db, User, uid) if uid else None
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


# --- Account settings (any signed-in user; ops use it as their profile area) ------------------------------------------

# Prefixes of the kinds sent by notify_ops; muting a prefix mutes every kind that starts with it.
NOTIFICATION_KINDS = ("application_", "attempt_review", "interview_submitted", "invite_response", "membership_ready",
                      "support_request", "integrity_", "staffing_offer_", "availability_review", "identity_review",
                      "offer_response", "proposal_submitted", "msa_signed", "pilot_feedback")


class NotificationPrefs(BaseModel):
    model_config = {"extra": "forbid"}
    # In-app notifications to show in the bell; email delivery is not configured in this environment.
    muted: list[str] = Field(default_factory=list, max_length=len(NOTIFICATION_KINDS))


class AccountIn(BaseModel):
    """Name and preferences only. Email, roles and security settings can't be changed here: role changes are an
    admin action, and email changes need verification (not built)."""
    model_config = {"extra": "forbid"}
    full_name: str = Field(min_length=2, max_length=200)
    timezone: str | None = Field(None, max_length=64)
    theme: Literal["system", "light", "dark"] = "system"

    @field_validator("full_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Enter your name (at least 2 characters)")
        return v
    reduced_motion: Literal["system", "reduce", "full"] = "system"
    notifications: NotificationPrefs = Field(default_factory=NotificationPrefs)


class PasswordIn(BaseModel):
    model_config = {"extra": "forbid"}
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


def _account_out(user: User) -> dict:
    prefs = user.preferences or {}
    return {"id": str(user.id), "email": user.email, "full_name": user.full_name, "roles": user.role_names,
            "timezone": prefs.get("timezone"), "theme": prefs.get("theme", "system"),
            "reduced_motion": prefs.get("reduced_motion", "system"),
            "notifications": {"muted": prefs.get("notifications", {}).get("muted", []), "kinds": list(NOTIFICATION_KINDS)},
            "password_changed_at": user.password_changed_at.isoformat() if user.password_changed_at else None,
            "role_note": "Roles are assigned by an administrator and can't be changed here."}


@router.get("/account")
def account(user: User = Depends(current_user)):
    return _account_out(user)


@router.put("/account")
def update_account(body: AccountIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from app.modules.experts.schemas import canonical_timezone

    tz = canonical_timezone(body.timezone) if body.timezone else None
    unknown = set(body.notifications.muted) - set(NOTIFICATION_KINDS)
    if unknown:
        raise DomainError("unknown_notification", f"Unknown notification type: {', '.join(sorted(unknown))}", 422)
    user.full_name = body.full_name.strip()
    user.preferences = {"timezone": tz, "theme": body.theme, "reduced_motion": body.reduced_motion,
                        "notifications": {"muted": sorted(set(body.notifications.muted))}}
    audit.record(db, actor_id=user.id, entity_type="user", entity_id=user.id, action="account_updated")
    db.commit()
    return _account_out(user)


@router.post("/password")
def change_password(body: PasswordIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Requires the current password. Every other session of this user is signed out; this one stays signed in."""
    from app.core import clock
    from app.core.security import SESSION_COOKIE, _token_hash
    from app.modules.auth.models import AuthSession

    user = get_locked(db, User, user.id)  # serialised with login: no old-password session can slip in after this
    if not verify_password(user.password_hash, body.current_password):
        raise DomainError("invalid_credentials", "Your current password is incorrect", 401)
    if body.new_password == body.current_password:
        raise DomainError("password_unchanged", "Choose a password you haven't just used", 422)
    if body.new_password.lower() in (user.email.lower(), user.email.split("@")[0].lower()):
        raise DomainError("password_weak", "Don't use your email address as your password", 422)
    user.password_hash = hash_password(body.new_password)
    user.password_changed_at = clock.now()
    keep = _token_hash(request.cookies.get(SESSION_COOKIE) or "")
    revoked = 0
    for s in db.scalars(select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))):
        if s.token_hash != keep:
            s.revoked_at = clock.now()
            revoked += 1
    audit.record(db, actor_id=user.id, entity_type="user", entity_id=user.id, action="password_changed", meta={"other_sessions_revoked": revoked})
    db.commit()
    return {"changed": True, "other_sessions_signed_out": revoked}
