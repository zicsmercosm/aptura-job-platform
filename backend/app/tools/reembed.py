"""Queue re-embedding of every confirmed profile and every project into the configured embedding space.

Run after changing EMBEDDING_PROVIDER, EMBEDDING_MODEL or EMBEDDING_DIMENSIONS, or after migration 0002:

    python -m app.tools.reembed            # queues events; the worker computes the vectors
    python -m app.tools.reembed --dry-run  # only counts

Vectors from the old space are left in place (expert_embeddings is keyed by space), never mixed with the new
ones: matching only compares vectors from the configured space. Safe to repeat; the handlers skip vectors that
are already current. Each event names its target space, and a worker configured for a different space refuses it
(the event fails visibly) instead of sending the text to a provider the operator did not choose.
Recreate the api and worker containers after changing .env first (`docker compose up -d --force-recreate api worker`)."""
import argparse
import sys

from sqlalchemy import select

import app.core.models_registry  # noqa: F401
from app.core import clock
from app.core.db import SessionLocal
from app.integrations.ai import get_embedder
from app.modules.experts.models import ExpertProfile
from app.modules.outbox.service import enqueue
from app.modules.projects.models import Project


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    space = get_embedder().space_id
    stamp = int(clock.now().timestamp())
    with SessionLocal() as db:
        experts = db.execute(select(ExpertProfile.id, ExpertProfile.profile_version).where(ExpertProfile.profile_confirmed_at.is_not(None))).all()
        projects = db.scalars(select(Project.id)).all()
        if not args.dry_run:
            for expert_id, version in experts:
                enqueue(db, "profile.confirmed", {"expert_id": str(expert_id), "profile_version": version, "embedding_space": space},
                        f"reembed:{space}:{expert_id}:{version}:{stamp}")
            for project_id in projects:
                enqueue(db, "project.changed", {"project_id": str(project_id), "embedding_space": space},
                        f"reembed:{space}:{project_id}:{stamp}")
            db.commit()
    verb = "Would queue" if args.dry_run else "Queued"
    print(f"{verb} {len(experts)} profile(s) and {len(projects)} project(s) for embedding space {space}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
