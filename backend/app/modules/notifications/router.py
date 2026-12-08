import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import get_db
from app.core.security import current_user
from app.modules.auth.models import User
from app.modules.notifications.models import Notification

router = APIRouter(prefix="/api/v1/me/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    id: uuid.UUID
    kind: str
    title: str
    body: str
    link: str | None
    read_at: datetime | None
    created_at: datetime
    project_id: uuid.UUID | None = None


class NotificationList(BaseModel):
    unread: int
    items: list[NotificationOut]


def _visible(request: Request, db: Session, user: User):
    """An expert sees all their own (non-staff) notifications. An ops user sees those for the projects in the current switcher view
    (validated against their assignments, so a revoked project's notifications disappear) plus their personal and
    platform-level ones in the All/platform views."""
    clause = Notification.user_id == user.id
    if not user.has_role("ops", "admin"):
        # Someone without a staff role now (an expert, or an ops user whose role was removed) never reads staff alerts
        # addressed to them earlier: those carry the back-office link or a platform audience. The quarantine flag is
        # not used for experts: an older writer (e.g. during a rollback) stores their personal alerts with the
        # column's quarantine default, and an expert never received staff alerts to quarantine. A former ops user who
        # isn't an expert doesn't see quarantined rows either.
        clause = clause & Notification.required_permission.is_(None) & (
            Notification.link.is_(None) | ~Notification.link.startswith("/ops/"))
        return clause if user.has_role("expert") else clause & Notification.scope_unresolved.is_(False)
    from app.modules.access.scope import SCOPE_HEADER, load_scope

    scope = load_scope(db, user, request.headers.get(SCOPE_HEADER))
    if not scope.is_admin:
        # Staff alerts of unknown project (legacy or written by an older API): never treated as platform-level. Every
        # staff alert, old or new, carries a back-office link; the flag alone doesn't make a row a staff alert, since an
        # older writer stores personal alerts (e.g. an expert invitation to an ops user who is also an expert, written
        # while their ops role was removed for a rollback) with the column's quarantine default.
        clause = clause & (Notification.scope_unresolved.is_(False) | Notification.link.is_(None)
                           | ~Notification.link.startswith("/ops/"))
        # A platform alert's audience is rechecked: a permission revoked since it was delivered hides it.
        clause = clause & (Notification.required_permission.is_(None)
                           | Notification.required_permission.in_(sorted(scope.permissions)))
    if scope.selection == "project":
        return clause & (Notification.project_id == scope.selected)
    in_view = scope.where(Notification.project_id)
    return clause & (in_view | Notification.project_id.is_(None))


@router.get("", response_model=NotificationList)
def list_notifications(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    clause = _visible(request, db, user)
    items = db.scalars(
        select(Notification).where(clause).order_by(Notification.created_at.desc()).limit(50)
    ).all()
    unread = db.scalar(
        select(func.count()).where(clause, Notification.read_at.is_(None))
    )
    return NotificationList(unread=unread or 0, items=[NotificationOut.model_validate(n, from_attributes=True) for n in items])


@router.post("/read-all", status_code=204)
def read_all(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(
        update(Notification)
        .where(_visible(request, db, user), Notification.read_at.is_(None))
        .values(read_at=clock.now())
    )
    db.commit()
