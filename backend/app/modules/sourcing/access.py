"""Job visibility, enforced server-side for listing, detail and applying.

public      : anyone, signed in or not.
internal    : experts already in the Aptura workforce (an accepted platform offer, or a current or past project
              engagement), plus anyone explicitly invited.
invite_only : only experts holding a live invitation.
Ops see the jobs of projects they manage (see app.modules.access). Campaign and referral links never change this; they only record attribution."""
import uuid

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile
from app.modules.jobs.models import Job
from app.modules.onboarding.models import Offer
from app.modules.projects.models import ProjectMembership
from app.modules.sourcing.models import JobInvitation

VISIBILITIES = ("public", "internal", "invite_only")


def expert_id_for(db: Session, user: User | None) -> uuid.UUID | None:
    if user is None:
        return None
    return db.scalar(select(ExpertProfile.id).where(ExpertProfile.user_id == user.id))


def _internal_clause(expert_id):
    return or_(
        exists().where(Offer.expert_id == expert_id, Offer.status == "accepted"),
        exists().where(ProjectMembership.expert_id == expert_id, ProjectMembership.status.in_(("assigned", "completed"))),
        # Removed after having worked on the project: still an internal expert. Removed before assignment: not.
        exists().where(ProjectMembership.expert_id == expert_id, ProjectMembership.status == "removed",
                       ProjectMembership.assigned_at.is_not(None)),
    )


def _invited_clause(expert_id):
    return exists().where(JobInvitation.job_id == Job.id, JobInvitation.expert_id == expert_id,
                          JobInvitation.status.not_in(("revoked", "declined")))  # a declined invitation ends access


def is_internal(db: Session, expert_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(_internal_clause(expert_id))))


def visible_clause(expert_id: uuid.UUID | None):
    """SQL predicate on Job for what a (possibly anonymous) non-ops user may see."""
    if expert_id is None:
        return Job.visibility == "public"
    return or_(Job.visibility == "public",
               (Job.visibility == "internal") & (_internal_clause(expert_id) | _invited_clause(expert_id)),
               (Job.visibility == "invite_only") & _invited_clause(expert_id))


def can_view(db: Session, job: Job, user: User | None) -> bool:
    if user is not None and user.has_role("ops", "admin"):
        # Ops preview any job of a project they manage (drafts included); otherwise what the public sees.
        from app.modules.access.scope import load_scope

        scope = load_scope(db, user)
        if scope.can_access(job.project_id) or (job.project_id is None and scope.has("talent.manage")):
            return True
        # Otherwise fall through to what the public or this account's expert profile may see (an expert+ops account
        # keeps its invitations to private jobs).
    if job.status != "published":
        return False
    eid = expert_id_for(db, user)
    return bool(db.scalar(select(Job.id).where(Job.id == job.id, visible_clause(eid))))


def can_view_expert(db: Session, job: Job, expert_id: uuid.UUID) -> bool:
    return job.status == "published" and bool(db.scalar(select(Job.id).where(Job.id == job.id, visible_clause(expert_id))))
