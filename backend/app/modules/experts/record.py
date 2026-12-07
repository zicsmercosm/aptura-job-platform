"""Back-office read model: the full expert record (cross-module read-only projection)."""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import not_found
from app.modules.applications.models import Application
from app.modules.assessments.models import AssessmentAttempt
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import User
from app.modules.experts import service
from app.modules.experts.models import ExpertDocument, ExpertNote, ExpertProfile, IntegritySignal
from app.modules.onboarding.models import IdentityVerification, Offer, SignedContract, ContractTemplate
from app.modules.onboarding.service import readiness
from app.modules.pools.models import PoolMembership, TalentPool
from app.modules.projects.models import ProjectMembership
from app.modules.projects.service import to_membership_out


def expert_record(db: Session, expert_id: uuid.UUID, scope=None) -> dict:
    """The full record for the talent-pool owner (scope None, an admin, or talent.manage). An ops user whose project
    the expert is linked to gets that project's slice (see _project_slice); anyone else gets the purpose-limited
    candidate summary used for talent discovery."""
    from app.modules.access.resolve import expert_access

    e = db.get(ExpertProfile, expert_id)
    if e is None:
        raise not_found("Expert")
    if scope is not None:
        level = expert_access(db, scope, expert_id)
        if level == "summary":
            return candidate_summary(db, e, scope)
        if level == "project":
            return _project_slice(db, e, scope, _full(db, e))
    return {**_full(db, e), "access": "full"}


def _names(db: Session, ids: set) -> dict:
    ids = {i for i in ids if i}
    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all()) if ids else {}


def _full(db: Session, e: ExpertProfile) -> dict:
    apps = db.scalars(select(Application).where(Application.expert_id == e.id).order_by(Application.submitted_at.desc())).all()
    attempts = db.scalars(select(AssessmentAttempt).where(AssessmentAttempt.expert_id == e.id).order_by(AssessmentAttempt.started_at.desc())).all()
    offers = db.scalars(select(Offer).where(Offer.expert_id == e.id).order_by(Offer.created_at.desc())).all()
    idvs = db.scalars(select(IdentityVerification).where(IdentityVerification.expert_id == e.id).order_by(IdentityVerification.created_at.desc())).all()
    contracts = db.execute(
        select(SignedContract, ContractTemplate.version, ContractTemplate.name)
        .join(ContractTemplate, ContractTemplate.id == SignedContract.template_id).where(SignedContract.expert_id == e.id)
    ).all()
    memberships = db.scalars(select(ProjectMembership).where(ProjectMembership.expert_id == e.id).order_by(ProjectMembership.created_at.desc())).all()
    notes = db.scalars(select(ExpertNote).where(ExpertNote.expert_id == e.id).order_by(ExpertNote.created_at.desc())).all()
    signals = db.scalars(select(IntegritySignal).where(IntegritySignal.expert_id == e.id)).all()
    pools = db.scalars(select(TalentPool.name).join(PoolMembership, PoolMembership.pool_id == TalentPool.id).where(PoolMembership.expert_id == e.id)).all()
    timeline = db.scalars(select(AuditEvent).where(AuditEvent.expert_id == e.id).order_by(AuditEvent.created_at.desc()).limit(200)).all()
    docs = db.scalars(select(ExpertDocument).where(ExpertDocument.expert_id == e.id).order_by(ExpertDocument.created_at.desc())).all()
    r = readiness(db, e.id)
    users = _names(db, {n.author_id for n in notes} | {ev.actor_id for ev in timeline})
    related = {s.related_expert_id: db.get(ExpertProfile, s.related_expert_id) for s in signals}
    return {
        "profile": service.to_profile_out(db, e, include_analysis=True).model_dump(mode="json"),
        "readiness": {
            "ready": r.ready, "offer": r.offer, "offer_id": str(r.offer_id) if r.offer_id else None, "identity": r.identity,
            "identity_reason": r.identity_reason, "msa": r.msa, "blockers": [{"code": b.code, "message": b.message} for b in r.blockers],
        },
        "applications": [
            {"id": str(a.id), "job_id": str(a.job_id), "job_title": a.job.title, "job_type": a.job.job_type, "status": a.status,
             "submitted_at": a.submitted_at.isoformat(), "decision_reason": a.decision_reason,
             "steps": [{"name": rq.version.definition.name, "status": rq.status, "carried_over": rq.carried_over} for rq in a.requirements]}
            for a in apps
        ],
        "attempts": [
            {"id": str(t.id), "assessment": t.version.definition.name, "version": t.version.version, "attempt_no": t.attempt_no,
             "status": t.status, "auto_score": t.auto_score, "final_score": t.final_score, "grading_source": t.grading_source,
             "decision_reason": t.decision_reason, "submitted_at": t.submitted_at.isoformat() if t.submitted_at else None,
             "valid_until": t.valid_until.isoformat() if t.valid_until else None}
            for t in attempts
        ],
        "offers": [{"id": str(o.id), "status": o.status, "rate": str(o.rate) if o.rate else None, "currency": o.currency,
                    "created_at": o.created_at.isoformat()} for o in offers],
        "identity": [{"id": str(i.id), "status": i.status, "document_type": i.document_type, "document_id": str(i.document_id) if i.document_id else None,
                      "reason": i.reason, "provider": i.provider, "created_at": i.created_at.isoformat()} for i in idvs],
        "contracts": [{"name": n, "version": v, "signed_at": c.signed_at.isoformat(), "typed_name": c.typed_name, "sha256": c.template_sha256}
                      for c, v, n in contracts],
        "memberships": [to_membership_out(db, m).model_dump(mode="json") for m in memberships],
        "documents": [{"id": str(d.id), "kind": d.kind, "filename": d.filename, "status": d.processing_status,
                       "created_at": d.created_at.isoformat()} for d in docs],
        "notes": [{"id": str(n.id), "body": n.body, "author": users.get(n.author_id), "created_at": n.created_at.isoformat()} for n in notes],
        "integrity_signals": [{"id": str(s.id), "kind": s.kind, "details": s.details, "status": s.status,
                               "related_expert_id": str(s.related_expert_id),
                               "related_expert_name": related[s.related_expert_id].full_name if related.get(s.related_expert_id) else None}
                              for s in signals],
        "pools": list(pools),
        "timeline": [{"at": ev.created_at.isoformat(), "actor": users.get(ev.actor_id, "System") if ev.actor_id else "System",
                      "action": ev.action, "entity_type": ev.entity_type, "from_state": ev.from_state, "to_state": ev.to_state,
                      "reason": ev.reason} for ev in timeline],
    }


def _project_slice(db: Session, e: ExpertProfile, scope, rec: dict) -> dict:
    """What an ops user may see about an expert who works with (or applied to) one of their projects: that project's
    applications, memberships, offers, notes and history; qualification results as evidence (scores and validity, no
    reviewer notes unless the attempt counts for their project); CVs but no identity documents, integrity signals or
    other projects' names, terms or documents."""
    from app.modules.access.resolve import offer_project, projects_of_attempt

    mine = scope.assigned
    apps = {a.id: a for a in db.scalars(select(Application).where(Application.expert_id == e.id)).all()}
    rec["applications"] = [a for a in rec["applications"] if apps[uuid.UUID(a["id"])].job.project_id in mine]
    attempts = {t.id: t for t in db.scalars(select(AssessmentAttempt).where(AssessmentAttempt.expert_id == e.id)).all()}
    out = []
    for a in rec["attempts"]:
        t = attempts[uuid.UUID(a["id"])]
        if projects_of_attempt(db, t) & mine:
            out.append(a)
        elif t.status in ("passed", "failed"):
            out.append({k: a[k] for k in ("id", "assessment", "version", "status", "final_score", "valid_until")}
                       | {"evidence_only": True})
    rec["attempts"] = out
    offers = {o.id: o for o in db.scalars(select(Offer).where(Offer.expert_id == e.id)).all()}
    rec["offers"] = [o for o in rec["offers"] if offer_project(db, offers[uuid.UUID(o["id"])]) in mine]
    rec["identity"] = []
    # Readiness says which platform step is outstanding, never an identity review's reason.
    from app.modules.intelligence.search import GENERIC_BLOCKERS

    rec["readiness"] = {**rec["readiness"], "identity_reason": None,
                        "blockers": [{"code": b["code"], "message": GENERIC_BLOCKERS.get(b["code"], "A platform onboarding step is outstanding")}
                                     for b in rec["readiness"]["blockers"]]}
    rec["contracts"] = [{"name": c["name"], "version": c["version"], "signed_at": c["signed_at"]} for c in rec["contracts"]]
    other = [m for m in rec["memberships"] if uuid.UUID(str(m["project_id"])) not in mine]
    rec["memberships"] = [m for m in rec["memberships"] if uuid.UUID(str(m["project_id"])) in mine]
    rec["other_engagements"] = sum(1 for m in other if m["status"] in ("assigned", "ready", "requirements_pending", "invited"))
    rec["documents"] = [d for d in rec["documents"] if d["kind"] == "cv"]
    notes = {n.id: n for n in db.scalars(select(ExpertNote).where(ExpertNote.expert_id == e.id)).all()}
    rec["notes"] = [n for n in rec["notes"] if notes[uuid.UUID(n["id"])].project_id in mine]
    rec["integrity_signals"] = []
    timeline = db.scalars(select(AuditEvent).where(AuditEvent.expert_id == e.id, AuditEvent.project_id.in_(mine or [uuid.uuid4()]))
                          .order_by(AuditEvent.created_at.desc()).limit(200)).all()
    users = _names(db, {ev.actor_id for ev in timeline})
    rec["timeline"] = [{"at": ev.created_at.isoformat(), "actor": users.get(ev.actor_id, "System") if ev.actor_id else "System",
                        "action": ev.action, "entity_type": ev.entity_type, "from_state": ev.from_state, "to_state": ev.to_state,
                        "reason": ev.reason} for ev in timeline]
    rec["access"] = "project"
    return rec


def candidate_summary(db: Session, e: ExpertProfile, scope) -> dict:
    """Purpose-limited summary for talent discovery: professional profile, skills and qualification evidence, and
    aggregate availability. No contact details, CV file, notes, history, identity or other projects' names."""
    from app.modules.intelligence.search import summarise

    s = summarise(db, e, scope)
    return {"access": "summary", "summary": s,
            "profile": {"id": str(e.id), "full_name": e.full_name, "headline": e.headline, "summary": e.summary,
                        "country": e.country, "years_experience": e.years_experience,
                        "skills": [{"name": x.skill.name, "evidence": x.evidence, "source": x.source} for x in e.skills],
                        "domains": [{"name": d.domain, "evidence": d.evidence} for d in e.domains],
                        "profile_confirmed_at": e.profile_confirmed_at.isoformat() if e.profile_confirmed_at else None}}
