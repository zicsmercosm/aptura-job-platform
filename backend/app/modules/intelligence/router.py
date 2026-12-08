import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.modules.access.scope import Scope, ops_scope
from app.modules.auth.models import User
from app.modules.intelligence.search import search
from app.modules.pools.models import TalentPool

router = APIRouter(prefix="/api/v1/ops", tags=["talent"])


@router.get("/talent")
def talent_search(
    q: str | None = None,
    skills: list[str] = Query(default_factory=list),
    domain: str | None = None,
    assessment_id: uuid.UUID | None = None,
    min_score: int | None = Query(None, ge=0, le=100),
    past_project_id: uuid.UUID | None = None,
    pool_id: uuid.UUID | None = None,
    ready_only: bool = False,
    scope: Scope = Depends(ops_scope),
    db: Session = Depends(get_db),
):
    """Talent discovery across the pool, as purpose-limited summaries (an ops user sees other projects only as a
    count). Filtering by a past project needs access to that project."""
    if past_project_id:
        scope.check(past_project_id, None, "Project")
    return search(db, q=q, skills=[s for s in skills if s.strip()], domain=domain, assessment_id=assessment_id,
                  min_score=min_score, past_project_id=past_project_id, pool_id=pool_id, ready_only=ready_only, scope=scope)


@router.get("/pools")
def pools(_: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    return [{"id": str(p.id), "name": p.name, "description": p.description} for p in db.scalars(select(TalentPool).order_by(TalentPool.name))]
