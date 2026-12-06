"""Topic -> handler. Handlers must be idempotent; they run inside the caller's transaction."""
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.integrations.ai import get_embedder
from app.integrations.ai.base import AIConfigError
from app.modules.assessments.service import grade_attempt
from app.modules.experts.cv import embed_profile, process_cv
from app.modules.projects.service import embed_project

class WrongWorker(AIConfigError):
    """This worker can't run the event, but a correctly configured one can: hand it back without charging an attempt."""


def _check_space(payload: dict) -> None:
    """Bulk re-embed events name the space they were queued for; refuse them on a differently configured worker."""
    wanted = payload.get("embedding_space")
    if wanted and wanted != get_embedder().space_id:
        raise WrongWorker(f"Event targets embedding space {wanted}, but this worker is configured for {get_embedder().space_id}")


def _embed_profile(db: Session, p: dict) -> None:
    _check_space(p)
    embed_profile(db, p["expert_id"], p["profile_version"])


def _embed_project(db: Session, p: dict) -> None:
    _check_space(p)
    embed_project(db, p["project_id"])


HANDLERS: dict[str, Callable[[Session, dict], None]] = {
    "cv.uploaded": lambda db, p: process_cv(db, p["document_id"], p["generation"]),
    "profile.confirmed": _embed_profile,
    "attempt.submitted": lambda db, p: grade_attempt(db, p["attempt_id"]),
    "project.changed": _embed_project,
}
