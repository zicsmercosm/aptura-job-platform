"""Project-scope authorisation for operations endpoints.

Every ops endpoint takes `scope: Scope = Depends(ops_scope)` instead of `require_ops`, then:

* lists filter with `scope.where(<project column>)` (and `scope.platform(<permission>)` for records with no project);
* a record addressed by id is resolved to its *actual* project on the server (`project_of_*` below) and checked with
  `scope.check(project_id, platform_permission)`; a project id sent by the browser is never trusted on its own.

The browser may narrow the view with the `X-Project-Scope` header (`<project id>`, `all` or `platform`). The header
is only a filter: it is validated against the user's active assignments on every request, so it can never widen
access, and a selection the user has lost access to is refused (403 `project_scope_forbidden`) so the shell can move
them to a project they still hold.

Denials for records outside the user's projects are 404s, so ids of other projects' records can't be probed."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy import false, select, true
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import DomainError, not_found
from app.core.security import require_ops
from app.modules.access.models import OpsPermission, OpsProjectAssignment
from app.modules.auth.models import User

SCOPE_HEADER = "X-Project-Scope"

# Platform-level tasks that have no project. Admins hold all of them; an ops user only by explicit delegation.
PERMISSIONS: dict[str, str] = {
    "projects.create": "Create new projects (the creator is assigned to the project they create).",
    "library.manage": "Create, edit and publish shared assessments and interviews (immutable versions).",
    "talent.manage": "General talent pool: evergreen jobs and applications, full expert records, platform onboarding "
                     "(offers, identity, contracts), general campaign links and unassigned support requests.",
    "compliance.manage": "Compliance owner: manage approved policy templates and review custom project policy requests.",
    "finance.manage": "Prepare and advance payouts, which combine an expert's approved work across projects.",
}


@dataclass(frozen=True)
class Scope:
    user: User
    is_admin: bool
    assigned: frozenset[uuid.UUID]
    permissions: frozenset[str]
    selected: uuid.UUID | None = None  # one project chosen in the switcher
    selection: str = "all"  # "project" | "all" | "platform"

    # --- What the user may access (authorisation) -------------------------------------------------------------
    def can_access(self, project_id: uuid.UUID | None) -> bool:
        return project_id is not None and (self.is_admin or project_id in self.assigned)

    def has(self, permission: str) -> bool:
        return self.is_admin or permission in self.permissions

    @property
    def has_platform_access(self) -> bool:
        return self.is_admin or bool(self.permissions)

    def check(self, project_id: uuid.UUID | None, platform_permission: str | None = None, what: str = "Record") -> None:
        """Raise 404 unless the record's own project is one the user manages; a record with no project needs the
        given platform permission (None: admin only)."""
        if project_id is None:
            if self.is_admin or (platform_permission and platform_permission in self.permissions):
                return
            raise not_found(what)
        if not self.can_access(project_id):
            raise not_found(what)

    def require(self, permission: str) -> None:
        if not self.has(permission):
            raise DomainError("permission_required", f"This needs the platform permission '{permission}', which "
                              "an admin can delegate", 403)

    # --- What the current view covers (switcher filter, never wider than the authorisation) -------------------
    @property
    def project_ids(self) -> frozenset[uuid.UUID] | None:
        """Projects the current view covers; None means every project (an admin's All projects view)."""
        if self.selection == "project":
            return frozenset({self.selected})  # type: ignore[arg-type]
        if self.selection == "platform":
            return frozenset()
        return None if self.is_admin else self.assigned

    def where(self, column):
        """SQL predicate restricting a project id column to the current view."""
        ids = self.project_ids
        if ids is None:
            return true()
        return column.in_(ids) if ids else false()

    def platform(self, permission: str | None = None) -> bool:
        """Whether the current view includes records with no project (evergreen recruitment, platform onboarding,
        unassigned support), and the user may see them."""
        if self.selection == "project":
            return False
        return self.is_admin or (permission is not None and permission in self.permissions)

    def where_or_platform(self, column, permission: str | None = None):
        """Project records in view, plus records with no project when platform() allows it."""
        clause = self.where(column)
        return clause | column.is_(None) if self.platform(permission) else clause

    def in_view(self, project_id: uuid.UUID | None, permission: str | None = None) -> bool:
        if project_id is None:
            return self.platform(permission)
        ids = self.project_ids
        return self.can_access(project_id) and (ids is None or project_id in ids)


def load_scope(db: Session, user: User, header: str | None = None) -> Scope:
    is_admin = user.has_role("admin")
    assigned = frozenset(db.scalars(select(OpsProjectAssignment.project_id).where(
        OpsProjectAssignment.user_id == user.id, OpsProjectAssignment.revoked_at.is_(None))).all())
    perms = frozenset(db.scalars(select(OpsPermission.permission).where(
        OpsPermission.user_id == user.id, OpsPermission.revoked_at.is_(None))).all())
    base = Scope(user=user, is_admin=is_admin, assigned=assigned, permissions=perms)
    value = (header or "").strip().lower()
    if value in ("", "all"):
        return base
    if value == "platform":
        if not base.has_platform_access:
            raise DomainError("project_scope_forbidden", "You don't manage shared platform records", 403)
        return Scope(user=user, is_admin=is_admin, assigned=assigned, permissions=perms, selection="platform")
    try:
        pid = uuid.UUID(value)
    except ValueError:
        raise DomainError("invalid_project_scope", "Unknown project scope", 422) from None
    if not base.can_access(pid) or (is_admin and not _project_exists(db, pid)):
        raise DomainError("project_scope_forbidden", "You no longer have access to this project", 403)
    return Scope(user=user, is_admin=is_admin, assigned=assigned, permissions=perms, selected=pid, selection="project")


def _project_exists(db: Session, pid: uuid.UUID) -> bool:
    from app.modules.projects.models import Project

    return db.scalar(select(Project.id).where(Project.id == pid)) is not None


def ops_scope(request: Request, user: User = Depends(require_ops), db: Session = Depends(get_db)) -> Scope:
    """FastAPI dependency: the signed-in ops/admin user with their project scope (re-read on every request, so a
    revoked assignment takes effect on the next call)."""
    return load_scope(db, user, request.headers.get(SCOPE_HEADER))


def require_permission(permission: str):
    def _dep(scope: Scope = Depends(ops_scope)) -> Scope:
        scope.require(permission)
        return scope

    return _dep


def require_admin_scope(scope: Scope = Depends(ops_scope)) -> Scope:
    if not scope.is_admin:
        raise DomainError("forbidden", "Only an admin can do this", 403)
    return scope
