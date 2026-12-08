"""Scoped work queues shared by the dashboard, the queue pages and the ops assistant, so a count and the list behind
it always agree and never include records from projects outside the current view."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.access.resolve import attempt_in_view, subject_projects
from app.modules.access.scope import Scope

REVIEW_STATUSES = ("auto_graded", "awaiting_review", "grading", "grading_failed")


def in_view_any(scope: Scope, projects: set, permission: str | None = "talent.manage") -> bool:
    return any(scope.in_view(p, permission) for p in projects)


def attempts_to_review(db: Session, scope: Scope) -> list:
    from app.modules.assessments.models import AssessmentAttempt

    # Set-based: the scope predicate runs in the query, so nothing outside the view is loaded or resolved.
    return list(db.scalars(select(AssessmentAttempt).where(AssessmentAttempt.status.in_(REVIEW_STATUSES),
                                                           attempt_in_view(scope))
                           .order_by(AssessmentAttempt.submitted_at)).all())


def integrity_signals(db: Session, scope: Scope, rows: list) -> list:
    return [s for s in rows if in_view_any(scope, subject_projects(db, s.subject_type, s.subject_id))]
