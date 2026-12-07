"""Targeted invitations, recommendations, campaign/referral/agency links, attribution and the sourcing funnel."""
import hashlib
import hmac
import secrets
import uuid
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.db import get_locked
from app.core.errors import DomainError, conflict, not_found
from app.modules.applications.models import Application
from app.modules.audit import service as audit
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile, ExpertSkill, Skill
from app.modules.jobs.models import Job
from app.modules.notifications.service import notify
from app.modules.sourcing import access
from app.modules.sourcing.models import CHANNELS, Attribution, CampaignLink, JobInvitation, LinkVisit


def _norm(s: str) -> str:
    return s.strip().lower()


def expert_skills(db: Session, expert_id: uuid.UUID) -> set[str]:
    return {_norm(n) for n in db.scalars(select(Skill.name).join(ExpertSkill, ExpertSkill.skill_id == Skill.id)
                                         .where(ExpertSkill.expert_id == expert_id))}


# --- Invitations ----------------------------------------------------------------------------------------------

def invite(db: Session, job: Job, expert_ids: list[uuid.UUID], message: str, actor: User) -> list[JobInvitation]:
    if job.status != "published":
        raise conflict("job_not_published", "Publish the job before inviting experts")
    out = []
    wanted = {_norm(s) for s in job.skills}
    for eid in dict.fromkeys(expert_ids):
        e = db.get(ExpertProfile, eid)
        if e is None:
            raise not_found("Expert")
        if e.profile_confirmed_at is None:
            raise conflict("profile_unconfirmed", f"{e.full_name} hasn't confirmed a profile yet")
        inv = db.scalar(select(JobInvitation).where(JobInvitation.job_id == job.id, JobInvitation.expert_id == eid))
        if inv is not None and inv.status not in ("revoked", "declined"):
            out.append(inv)
            continue
        matched = sorted(wanted & expert_skills(db, eid))
        if inv is None:
            inv = JobInvitation(job_id=job.id, expert_id=eid)
            db.add(inv)
        inv.status, inv.message, inv.invited_by, inv.responded_at = "sent", message[:2000], actor.id, None
        inv.reason = f"Matched skills: {', '.join(matched)}" if matched else "Selected by ops"
        db.flush()
        notify(db, e.user_id, "job_invitation", f"You're invited to apply: {job.title}", message[:300] or job.summary,
               f"/jobs/{job.id}")
        audit.record(db, actor_id=actor.id, entity_type="job_invitation", entity_id=inv.id, expert_id=eid,
                     action="job_invited", meta={"job_id": str(job.id), "visibility": job.visibility})
        out.append(inv)
    return out


def revoke(db: Session, invitation_id: uuid.UUID, actor: User) -> JobInvitation:
    inv = get_locked(db, JobInvitation, invitation_id)
    if inv is None:
        raise not_found("Invitation")
    if inv.status == "applied":
        raise conflict("already_applied", "The expert already applied; manage the application instead")
    inv.status = "revoked"
    audit.record(db, actor_id=actor.id, entity_type="job_invitation", entity_id=inv.id, expert_id=inv.expert_id,
                 action="job_invitation_revoked")
    return inv


def decline(db: Session, expert: ExpertProfile, invitation_id: uuid.UUID) -> JobInvitation:
    inv = get_locked(db, JobInvitation, invitation_id)  # serialised with revoke: a revocation is never overwritten
    if inv is None or inv.expert_id != expert.id or inv.status == "revoked":
        raise not_found("Invitation")
    if inv.status == "applied":
        raise conflict("already_applied", "You already applied")
    inv.status, inv.responded_at = "declined", clock.now()
    return inv


def mark_viewed(db: Session, job: Job, expert_id: uuid.UUID | None) -> None:
    if expert_id is None:
        return
    # Conditional write: applies only while the row is still 'sent', so a concurrent revocation is never overwritten.
    db.execute(update(JobInvitation).where(JobInvitation.job_id == job.id, JobInvitation.expert_id == expert_id,
                                           JobInvitation.status == "sent").values(status="viewed"))


def my_invitations(db: Session, expert: ExpertProfile) -> list[dict]:
    rows = db.execute(select(JobInvitation, Job).join(Job, Job.id == JobInvitation.job_id)
                      .where(JobInvitation.expert_id == expert.id, JobInvitation.status.in_(("sent", "viewed")),
                             Job.status == "published").order_by(JobInvitation.created_at.desc())).all()
    return [{"id": str(i.id), "job_id": str(j.id), "job_title": j.title, "message": i.message, "status": i.status,
             "visibility": j.visibility, "created_at": i.created_at.isoformat() if i.created_at else None} for i, j in rows]


def job_invitations(db: Session, job_id: uuid.UUID) -> list[dict]:
    rows = db.execute(select(JobInvitation, ExpertProfile.full_name).join(ExpertProfile, ExpertProfile.id == JobInvitation.expert_id)
                      .where(JobInvitation.job_id == job_id).order_by(JobInvitation.created_at)).all()
    return [{"id": str(i.id), "expert_id": str(i.expert_id), "name": n, "status": i.status, "reason": i.reason,
             "created_at": i.created_at.isoformat() if i.created_at else None} for i, n in rows]


# --- Recommendations ------------------------------------------------------------------------------------------

def suggested_experts(db: Session, job: Job, limit: int = 20) -> list[dict]:
    """Deterministic: confirmed experts who can see the job (or could be invited), ranked by skill overlap.
    Names and demographics play no part in the ranking."""
    wanted = {_norm(s) for s in job.skills}
    applied = set(db.scalars(select(Application.expert_id).where(Application.job_id == job.id)))
    invited = set(db.scalars(select(JobInvitation.expert_id).where(JobInvitation.job_id == job.id,
                                                                  JobInvitation.status != "revoked")))
    out = []
    for e in db.scalars(select(ExpertProfile).where(ExpertProfile.profile_confirmed_at.is_not(None))).all():
        if e.id in applied or e.id in invited:
            continue
        matched = sorted(wanted & expert_skills(db, e.id))
        if wanted and not matched:
            continue
        out.append({"expert_id": str(e.id), "name": e.full_name, "headline": e.headline, "matched_skills": matched,
                    "missing_skills": sorted(wanted - set(matched)), "internal": access.is_internal(db, e.id)})
    out.sort(key=lambda r: (-len(r["matched_skills"]), not r["internal"], r["expert_id"]))  # stable, name-independent
    return out[:limit]


def recommendations(db: Session, expert: ExpertProfile, limit: int = 10) -> list[dict]:
    mine = expert_skills(db, expert.id)
    applied = set(db.scalars(select(Application.job_id).where(Application.expert_id == expert.id)))
    declined = set(db.scalars(select(JobInvitation.job_id).where(JobInvitation.expert_id == expert.id,
                                                                JobInvitation.status == "declined")))
    invited = set(db.scalars(select(JobInvitation.job_id).where(JobInvitation.expert_id == expert.id,
                                                               JobInvitation.status.in_(("sent", "viewed")))))
    jobs = db.scalars(select(Job).where(Job.status == "published", access.visible_clause(expert.id))).unique().all()
    out = []
    for j in jobs:
        if j.id in applied or j.id in declined:
            continue
        matched = sorted(mine & {_norm(s) for s in j.skills})
        if not matched and j.id not in invited:
            continue
        out.append({"job_id": str(j.id), "title": j.title, "summary": j.summary, "visibility": j.visibility,
                    "invited": j.id in invited, "matched_skills": matched,
                    "reason": ("You were invited" if j.id in invited else "") +
                              (f"{'; ' if j.id in invited and matched else ''}Matches your skills: {', '.join(matched)}" if matched else "")})
    out.sort(key=lambda r: (not r["invited"], -len(r["matched_skills"]), r["title"]))
    return out[:limit]


# --- Links ----------------------------------------------------------------------------------------------------

def _new_code() -> str:
    return secrets.token_urlsafe(16)  # 128 bits


CREDITED_LINK_CHANNELS = ("agency", "outbound", "referral")  # links that can earn referral credit, always for one job


def create_link(db: Session, job_id: uuid.UUID | None, channel: str, label: str, agency_name: str | None,
                expires_at: datetime | None, actor: User) -> CampaignLink:
    if channel not in CHANNELS or channel == "referral":
        raise DomainError("invalid_channel", "Ops links are inbound (campaign), outbound or agency", 422)
    if channel == "agency" and not (agency_name or "").strip():
        raise DomainError("agency_required", "Name the agency", 422)
    if channel in CREDITED_LINK_CHANNELS and job_id is None:
        # A referral can't exist without a job: only campaign links may be general, and those are for reporting.
        raise DomainError("job_required", "Agency and outbound links must be for a specific job", 422)
    if job_id is not None and db.get(Job, job_id) is None:
        raise not_found("Job")
    link = CampaignLink(code=_new_code(), job_id=job_id, channel=channel, label=label.strip()[:120],
                        agency_name=(agency_name or "").strip() or None, created_by=actor.id, expires_at=expires_at)
    db.add(link)
    db.flush()
    audit.record(db, actor_id=actor.id, entity_type="campaign_link", entity_id=link.id, action="link_created",
                 meta={"channel": channel, "job_id": str(job_id) if job_id else None})
    return link


def referral_link(db: Session, expert: ExpertProfile, job: Job) -> CampaignLink:
    if not access.can_view_expert(db, job, expert.id):
        raise not_found("Open job")
    if job.visibility == "invite_only":
        raise conflict("not_referrable", "Invite-only roles can't be shared; ops invite people directly")
    link = db.scalar(select(CampaignLink).where(CampaignLink.job_id == job.id, CampaignLink.referrer_expert_id == expert.id,
                                                CampaignLink.channel == "referral", CampaignLink.active.is_(True)))
    if link is None:
        link = CampaignLink(code=_new_code(), job_id=job.id, channel="referral", label=f"Referral by {expert.full_name}",
                            referrer_expert_id=expert.id)
        db.add(link)
        db.flush()
    return link


def deactivate(db: Session, link_id: uuid.UUID, actor: User) -> CampaignLink:
    link = db.get(CampaignLink, link_id)
    if link is None:
        raise not_found("Link")
    link.active = False
    audit.record(db, actor_id=actor.id, entity_type="campaign_link", entity_id=link.id, action="link_deactivated")
    return link


def live_link(db: Session, code: str | None) -> CampaignLink | None:
    if not code or len(code) > 64:
        return None
    link = db.scalar(select(CampaignLink).where(CampaignLink.code == code))
    if link is None or not link.active or (link.expires_at and link.expires_at <= clock.now()):
        return None
    return link


def _visitor_hash(visitor_id: str) -> str:
    key = get_settings().secret_key.encode()
    return hmac.new(key, visitor_id.encode(), hashlib.sha256).hexdigest()


def resolve(db: Session, code: str, visitor_id: str | None, user: User | None) -> dict:
    """Record a visit and say where the link leads. The job is only revealed if this visitor may see it."""
    link = live_link(db, code)
    if link is None:
        raise not_found("Link")
    if visitor_id and 8 <= len(visitor_id) <= 64:
        db.execute(insert(LinkVisit).values(id=uuid.uuid4(), link_id=link.id, visitor_hash=_visitor_hash(visitor_id),
                                            day=clock.now().date(), created_at=clock.now())
                   .on_conflict_do_nothing(constraint="uq_link_visit"))
    out = {"code": code, "channel": link.channel, "job_id": None, "requires_sign_in": False}
    if link.job_id:
        job = db.get(Job, link.job_id)
        if job and access.can_view(db, job, user):
            out["job_id"] = str(job.id)
        elif user is None and job and job.status == "published" and job.visibility != "public":
            out["requires_sign_in"] = True
    return out


# --- Attribution ----------------------------------------------------------------------------------------------

def _record(db: Session, expert_id, job_id, channel, link=None, invitation=None, application_id=None, note=None) -> None:
    db.execute(insert(Attribution).values(
        id=uuid.uuid4(), expert_id=expert_id, job_id=job_id, application_id=application_id, channel=channel,
        link_id=link.id if link else None, invitation_id=invitation.id if invitation else None, note=note,
    ).on_conflict_do_nothing(constraint="uq_attribution_expert_job"))


def attribute_signup(db: Session, profile: ExpertProfile, ref: str | None) -> None:
    link = live_link(db, ref)
    _record(db, profile.id, None, link.channel if link else "inbound", link=link)


def attribute_application(db: Session, expert: ExpertProfile, job: Job, application: Application, ref: str | None) -> str:
    """Credit goes to whoever brought the expert to this job (product owner's rule): a live ops invitation (outbound,
    credited to the ops user who sent it) > a valid link for this job, used now or at sign-up > nobody (inbound: the
    expert found it in the pool). A referral always belongs to a job: a link never credits any other job, a general
    campaign link only reports, and an expert's own link never counts. Decided once, server-side."""
    inv = db.scalar(select(JobInvitation).where(JobInvitation.job_id == job.id, JobInvitation.expert_id == expert.id,
                                                JobInvitation.status.in_(("sent", "viewed"))).with_for_update())
    link = live_link(db, ref)
    self_referral = bool(link and link.referrer_expert_id == expert.id)
    if link and (link.job_id not in (None, job.id) or self_referral):
        link = None
    if link and link.job_id is None and link.channel in CREDITED_LINK_CHANNELS:
        link = None  # an old general agency/outbound link: no credit
    if inv is None and (link is None or link.job_id is None):
        # No invitation and no link for this job used now (at most a general campaign, which only reports): a
        # sign-up through this job's own link brought them to this job, so that link takes the credit.
        signup = db.scalar(select(Attribution).where(Attribution.expert_id == expert.id, Attribution.job_id.is_(None)))
        first = db.get(CampaignLink, signup.link_id) if signup and signup.link_id else None
        if first is not None and first.job_id == job.id and first.referrer_expert_id != expert.id:
            link = first
    if inv is not None:
        inv.status, inv.responded_at = "applied", clock.now()
        channel, link = "outbound", None
    elif link is not None:
        channel = link.channel  # a general campaign link is "inbound": reported, never credited
    else:
        channel = "inbound"
    note = "own referral link not counted" if self_referral and inv is None else (
        "found in the pool: no referral credit" if channel == "inbound" and link is None else None)
    _record(db, expert.id, job.id, channel, link=link, invitation=inv, application_id=application.id, note=note)
    return channel


def membership_credit(db: Session, membership) -> dict:
    """Who brought the expert to this project, for referral rewards. Every membership starts with an ops invitation;
    if the expert had already applied to one of the project's jobs, that application led to it and carries its credit
    (an invitation, a job link, or none when found in the pool). Otherwise ops brought the expert from the pool and the
    ops user who sent the project invitation is credited. An application made after the membership never replaces it."""
    from app.modules.auth.models import User

    from app.modules.applications.models import Application

    # Event times from the application clock, not transaction-start defaults: an application submitted while the
    # invitation request was running still counts as before it.
    invited_at = membership.invited_at or membership.created_at
    row = db.execute(select(Attribution, Job).join(Job, Job.id == Attribution.job_id)
        .join(Application, Application.id == Attribution.application_id).where(
        Attribution.expert_id == membership.expert_id, Job.project_id == membership.project_id,
        Application.submitted_at <= invited_at).order_by(Application.submitted_at).limit(1)).first()
    if row is not None:
        a, _job = row
        out = {"channel": a.channel, "via": "application", "credited_to": None}
        if a.channel == "outbound" and a.invitation_id:
            inv = db.get(JobInvitation, a.invitation_id)
            u = db.get(User, inv.invited_by) if inv and inv.invited_by else None
            out["credited_to"] = u.email if u else "ops"
        elif a.link_id:
            link = db.get(CampaignLink, a.link_id)
            if link is None or link.job_id != a.job_id:
                return out  # a general campaign link is kept for reporting only: no referral credit
            referrer = db.get(ExpertProfile, link.referrer_expert_id).full_name if link.referrer_expert_id else None
            out["credited_to"] = link.agency_name or referrer or link.label
        return out
    u = db.get(User, membership.invited_by) if membership.invited_by else None
    return {"channel": "outbound", "via": "project_invitation", "credited_to": u.email if u else "ops"}


def application_channel(db: Session, application_id: uuid.UUID) -> str | None:
    return db.scalar(select(Attribution.channel).where(Attribution.application_id == application_id))


# --- Funnel ---------------------------------------------------------------------------------------------------

STAGES = ("visits", "applied", "reached_review", "accepted")


def funnel(db: Session, job_id: uuid.UUID | None = None, job_where=None, include_jobless: bool = False) -> dict:
    """Counts per channel from recorded rows only: link visits, attributed applications, and application status
    changes in the audit log (an application that reached review once counts even if later rejected).
    `job_where` (a predicate on Job) limits the overall funnel to the caller's project scope; `include_jobless` keeps
    visits to general campaigns (no job) for callers whose view includes platform records."""
    rows = {c: dict.fromkeys(STAGES, 0) for c in CHANNELS}
    visits = select(CampaignLink.channel, func.count(LinkVisit.id)).join(LinkVisit, LinkVisit.link_id == CampaignLink.id)
    scoped_jobs = select(Job.id).where(job_where) if job_where is not None else None
    if scoped_jobs is not None:
        in_jobs = CampaignLink.job_id.in_(scoped_jobs)
        visits = visits.where(in_jobs | CampaignLink.job_id.is_(None) if include_jobless else in_jobs)
    if job_id:
        visits = visits.where(CampaignLink.job_id == job_id)
    for ch, n in db.execute(visits.group_by(CampaignLink.channel)).all():
        rows[ch]["visits"] = n
    att = select(Attribution.channel, Attribution.application_id).where(Attribution.application_id.is_not(None))
    if scoped_jobs is not None:
        att = att.where(Attribution.job_id.in_(scoped_jobs))
    if job_id:
        att = att.where(Attribution.job_id == job_id)
    by_app = dict((a, c) for c, a in db.execute(att).all())
    for c in by_app.values():
        rows[c]["applied"] += 1
    if by_app:
        for stage, state in (("reached_review", "under_review"), ("accepted", "accepted")):
            ids = set(db.scalars(select(AuditEvent.entity_id).where(AuditEvent.entity_type == "application",
                                                                    AuditEvent.to_state == state,
                                                                    AuditEvent.entity_id.in_(list(by_app)))))
            for a in ids:
                rows[by_app[a]][stage] += 1
    inv = select(func.count(JobInvitation.id)).where(JobInvitation.status != "revoked")
    if scoped_jobs is not None:
        inv = inv.where(JobInvitation.job_id.in_(scoped_jobs))
    if job_id:
        inv = inv.where(JobInvitation.job_id == job_id)
    total = {s: sum(r[s] for r in rows.values()) for s in STAGES}
    return {"stages": list(STAGES), "channels": rows, "total": total, "invitations_sent": db.scalar(inv) or 0,
            "note": "Visits are unique browsers per link per day. Applications without a link or invitation count as inbound."}


def link_stats(db: Session, link_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int, int]]:
    """(visits, signups, applications) per link, in two grouped queries."""
    if not link_ids:
        return {}
    visits = dict(db.execute(select(LinkVisit.link_id, func.count()).where(LinkVisit.link_id.in_(link_ids))
                             .group_by(LinkVisit.link_id)).all())
    attr = db.execute(select(Attribution.link_id, func.count().filter(Attribution.job_id.is_(None)),
                             func.count().filter(Attribution.application_id.is_not(None)))
                      .where(Attribution.link_id.in_(link_ids)).group_by(Attribution.link_id)).all()
    by_link = {lid: (su, ap) for lid, su, ap in attr}
    return {lid: (visits.get(lid, 0), *by_link.get(lid, (0, 0))) for lid in link_ids}


def link_out(db: Session, link: CampaignLink, stats: tuple[int, int, int] | None = None) -> dict:
    visits, signups, apps = stats if stats is not None else link_stats(db, [link.id])[link.id]
    referrer = db.get(ExpertProfile, link.referrer_expert_id).full_name if link.referrer_expert_id else None
    return {"id": str(link.id), "code": link.code, "path": f"/r/{link.code}", "job_id": str(link.job_id) if link.job_id else None,
            "channel": link.channel, "label": link.label, "agency_name": link.agency_name, "referrer": referrer,
            "active": link.active, "expires_at": link.expires_at.isoformat() if link.expires_at else None,
            "visits": visits, "signups": signups, "applications": apps}
