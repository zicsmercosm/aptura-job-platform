import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models import User, UserRole
from app.modules.notifications.models import Notification


def notify(db: Session, user_id: uuid.UUID, kind: str, title: str, body: str = "", link: str | None = None,
           project_id: uuid.UUID | None = None, required_permission: str | None = None) -> None:
    db.add(Notification(user_id=user_id, kind=kind, title=title, body=body, link=link, project_id=project_id,
                        scope_unresolved=False, required_permission=required_permission))  # explicit: the column's server default quarantines (0016)


def ops_recipients(db: Session, project_id: uuid.UUID | None, permission: str = "talent.manage") -> set[uuid.UUID]:
    """Admins, plus the ops users who manage the project (or, for a platform-level event with no project, those
    delegated the matching platform permission). Ops users without access never hear about other projects."""
    from app.modules.access.models import OpsPermission, OpsProjectAssignment

    ids = set(db.scalars(select(UserRole.user_id).where(UserRole.role == "admin")).all())
    if project_id is not None:
        ids |= set(db.scalars(select(OpsProjectAssignment.user_id).where(
            OpsProjectAssignment.project_id == project_id, OpsProjectAssignment.revoked_at.is_(None))).all())
    else:
        ids |= set(db.scalars(select(OpsPermission.user_id).where(
            OpsPermission.permission == permission, OpsPermission.revoked_at.is_(None))).all())
    # Only users who still hold an ops or admin role.
    staff = set(db.scalars(select(UserRole.user_id).where(UserRole.role.in_(("ops", "admin")))).all())
    return ids & staff


def notify_ops(db: Session, kind: str, title: str, body: str = "", link: str | None = None, *,
               project_id: uuid.UUID | None, permission: str = "talent.manage") -> None:
    """Fan out to the ops users responsible for `project_id` (see ops_recipients). The project is required so every
    caller decides it explicitly; None means a platform-level event."""
    ops_ids = ops_recipients(db, project_id, permission)
    # An ops user can mute groups of routine ops notifications in account settings (prefix match on the kind).
    muted = {u.id: (u.preferences or {}).get("notifications", {}).get("muted", [])
             for u in db.scalars(select(User).where(User.id.in_(ops_ids))).all()} if ops_ids else {}
    for uid in ops_ids:
        if any(kind.startswith(m) for m in muted.get(uid, [])):
            continue
        # A platform-level alert keeps its audience, rechecked on read (a revoked permission hides it).
        notify(db, uid, kind, title, body, link, project_id, required_permission=permission if project_id is None else None)


__all__ = ["notify", "notify_ops", "ops_recipients", "User"]


def notify_ops_projects(db: Session, kind: str, title: str, body: str, link: str | None, project_ids,
                        permission: str = "talent.manage") -> None:
    """notify_ops for a record that counts for several projects (a shared qualification): each project's team is told
    once, and a platform-level record (None) goes to the platform permission holders."""
    for pid in sorted(set(project_ids), key=lambda x: (x is None, str(x))):
        notify_ops(db, kind, title, body, link, project_id=pid, permission=permission)
