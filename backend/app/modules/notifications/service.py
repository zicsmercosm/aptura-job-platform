import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models import User, UserRole
from app.modules.notifications.models import Notification


def notify(db: Session, user_id: uuid.UUID, kind: str, title: str, body: str = "", link: str | None = None) -> None:
    db.add(Notification(user_id=user_id, kind=kind, title=title, body=body, link=link))


def notify_ops(db: Session, kind: str, title: str, body: str = "", link: str | None = None) -> None:
    """Fan out to every ops user (fine for a single sourcing team; a work queue would replace this at scale)."""
    ops_ids = db.scalars(select(UserRole.user_id).where(UserRole.role == "ops")).all()
    for uid in set(ops_ids):
        notify(db, uid, kind, title, body, link)


__all__ = ["notify", "notify_ops", "User"]
