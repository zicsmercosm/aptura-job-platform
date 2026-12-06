"""Topic -> handler. Handlers must be idempotent; they run inside the caller's transaction."""
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.modules.assessments.service import grade_attempt
from app.modules.experts.cv import embed_profile, process_cv
from app.modules.projects.service import embed_project

HANDLERS: dict[str, Callable[[Session, dict], None]] = {
    "cv.uploaded": lambda db, p: process_cv(db, p["document_id"], p["generation"]),
    "profile.confirmed": lambda db, p: embed_profile(db, p["expert_id"], p["profile_version"]),
    "attempt.submitted": lambda db, p: grade_attempt(db, p["attempt_id"]),
    "project.changed": lambda db, p: embed_project(db, p["project_id"]),
}
