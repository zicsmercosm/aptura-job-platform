"""Staffing requests on a project workspace, offers of extra hours that reserve capacity, and acceptance.

Lock order everywhere: staffing request row, then the expert/week availability row, then the membership, then the
reservation. Ending a membership locks only the membership row, so it serialises with offers and acceptances
without forming a cycle.
Offers to people not yet on the project go through the existing invitation and assignment flow; a staffing offer
is for additional hours from an assigned member."""
import uuid
from datetime import date, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.db import get_locked
from app.core.errors import Blocker, DomainError, conflict, not_found
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.experts.models import ExpertProfile, ExpertSkill, Skill
from app.modules.notifications.service import notify, notify_ops
from app.modules.projects.models import Project, ProjectMembership
from app.modules.workforce import calendar, service
from app.modules.workforce.models import AllocationReservation, StaffingRequest, WeeklyAllocation

OPEN = ("open", "partially_filled")


def create(db: Session, project: Project, week: date, mode: str, hours: float | None, skills: list[str], urgency: str,
           role: str | None, notes: str, actor: User, tasks: int | None = None) -> StaffingRequest:
    service.week_or_error(week)
    # The project-row lock that project edits take, held to commit, and the range re-read under it: a range change
    # either retargets this request (it commits first) or is already visible here, never neither.
    project = get_locked(db, Project, project.id)
    if (hours is None) == (tasks is None):
        raise DomainError("hours_or_tasks", "Give the demand in hours or in tasks, not both", 422)
    if tasks is not None:
        # Capacity is always minutes; tasks are converted with the project's expected minutes per task.
        if project.task_minutes is None:
            raise DomainError("not_task_based", "Demand in tasks needs a task-based project with minutes per task", 422)
        minutes = tasks * project.task_minutes[1]  # planned at the slowest expected pace, so the hours are enough
    else:
        minutes = round(hours * 60)
    if minutes <= 0:
        raise DomainError("invalid_hours", "Request at least some hours", 422)
    if project.status == "closed":
        raise conflict("project_closed", "This project is closed")
    r = StaffingRequest(project_id=project.id, week_start=week, mode=mode, minutes=minutes, tasks=tasks,
                        skills=sorted({s.strip().lower() for s in skills if s.strip()}), urgency=urgency, role=role,
                        notes=notes, created_by=actor.id)
    db.add(r)
    db.flush()
    _refresh_status(db, r)  # a target already met by existing commitments starts as filled
    audit.record(db, actor_id=actor.id, entity_type="staffing_request", entity_id=r.id, action="staffing_request_created",
                 meta={"project_id": str(project.id), "week_start": week.isoformat(), "mode": mode, "minutes": minutes,
                       "tasks": tasks})
    return r


def retarget_task_requests(db: Session, project: Project, actor: User) -> list[StaffingRequest]:
    """After a project's minutes-per-task range changes: every current or future request given in tasks gets its
    minute target recalculated at the new slowest pace (tasks x maximum minutes), and its status re-evaluated, so a
    request can't count as filled at a total planned for the old range. Past weeks and closed requests keep their
    history."""
    tm = project.task_minutes
    changed = []
    if tm is None:
        return changed
    week = calendar.current_week()
    rows = db.scalars(select(StaffingRequest).where(
        StaffingRequest.project_id == project.id, StaffingRequest.tasks.is_not(None),
        StaffingRequest.week_start >= week, StaffingRequest.status.in_(OPEN + ("filled",))).with_for_update(of=StaffingRequest)).all()
    for r in rows:
        minutes = r.tasks * tm[1]
        if minutes == r.minutes:
            continue
        before, r.minutes, r.status = r.minutes, minutes, "open"
        _refresh_status(db, r)
        changed.append(r)
        audit.record(db, actor_id=actor.id, entity_type="staffing_request", entity_id=r.id, project_id=project.id,
                     action="staffing_request_retargeted",
                     meta={"tasks": r.tasks, "minutes_before": before, "minutes": minutes, "task_minutes": list(tm)})
    return changed


def lock_project_commitments(db: Session, project_id: uuid.UUID) -> None:
    """Transaction-scoped advisory lock on a project's committed minutes. Offer acceptances take it after their row
    locks and before reading the project's committed total; anything that adds recurring commitments to the project
    (assigning a member) takes it too, so the demand check and the new commitment are one step."""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"staffing:{project_id}"})


def project_committed(db: Session, project_id: uuid.UUID, week: date) -> int:
    total = 0
    experts = {m.expert_id for m, _ in service._valid_memberships(db, week, project_id=project_id)}
    experts |= set(db.scalars(select(WeeklyAllocation.expert_id).where(
        WeeklyAllocation.project_id == project_id, WeeklyAllocation.week_start == week, WeeklyAllocation.state == "committed")))
    for eid in experts:
        total += sum(c["total_minutes"] for c in service.commitments(db, eid, week) if c["project_id"] == str(project_id))
    return total


def _sum(db: Session, request_id: uuid.UUID, status: str) -> int:
    stmt = select(func.coalesce(func.sum(AllocationReservation.minutes), 0)).where(
        AllocationReservation.staffing_request_id == request_id, AllocationReservation.status == status)
    if status == "offered":
        stmt = stmt.where(AllocationReservation.expires_at > clock.now())
    return int(db.scalar(stmt))


def _range(tm) -> dict | None:
    return {"min": tm[0], "max": tm[1]} if tm else None


def summary(db: Session, r: StaffingRequest) -> dict:
    offered, accepted = _sum(db, r.id, "offered"), _sum(db, r.id, "accepted")
    allocated = project_committed(db, r.project_id, r.week_start)
    # incremental: the request is for extra minutes on top of what exists, filled only by its own offers.
    # target: the request is for a project total, so existing commitments count toward it (no double counting).
    filled = accepted if r.mode == "incremental" else allocated
    remaining = max(0, r.minutes - filled - offered)
    tm = r.project.task_minutes
    return {"pay_basis": r.project.pay_basis or "hour", "task_minutes": _range(tm), "required_tasks": r.tasks,
            # Expected tasks the remaining time covers, at the slowest and fastest expected pace.
            "remaining_tasks": {"min": remaining // tm[1], "max": remaining // tm[0]} if tm else None,
            "id": str(r.id), "project_id": str(r.project_id), "project_name": r.project.name,
            "week_start": r.week_start.isoformat(), "mode": r.mode, "required_minutes": r.minutes,
            "project_allocated_minutes": allocated, "accepted_minutes": accepted, "pending_minutes": offered,
            "remaining_minutes": remaining, "skills": r.skills, "urgency": r.urgency, "role": r.role, "notes": r.notes,
            "status": r.status, "created_at": r.created_at.isoformat() if r.created_at else None}


def _refresh_status(db: Session, r: StaffingRequest) -> None:
    if r.status not in OPEN:
        return
    s = summary(db, r)
    filled = s["accepted_minutes"] if r.mode == "incremental" else s["project_allocated_minutes"]
    r.status = "filled" if filled >= r.minutes else "partially_filled" if s["accepted_minutes"] > 0 or (
        r.mode == "target" and filled > 0) else "open"


def _skills(db: Session, expert_id: uuid.UUID) -> set[str]:
    return {s.lower() for s in db.scalars(select(Skill.name).join(ExpertSkill, ExpertSkill.skill_id == Skill.id)
                                           .where(ExpertSkill.expert_id == expert_id))}


def candidates(db: Session, r: StaffingRequest) -> dict:
    """Two views: current team members (can be offered extra hours here) and pool experts with confirmed spare
    capacity (a new engagement goes through the project's invitation flow). Unknown capacity is listed separately
    and never ranked as spare."""
    wanted = set(r.skills)
    team, pool = [], []
    members = db.scalars(select(ProjectMembership).where(ProjectMembership.project_id == r.project_id,
                                                         ProjectMembership.status == "assigned")).all()
    member_ids = {m.expert_id for m in members}
    for m in members:
        e = db.get(ExpertProfile, m.expert_id)
        cap = service.capacity(db, e.id, r.week_start)
        team.append({"expert_id": str(e.id), "name": e.full_name, "membership_id": str(m.id), "capacity": cap,
                     "matched_skills": sorted(wanted & _skills(db, e.id)), "offerable": bool(cap["spare_minutes"])})
    rows = db.scalars(select(ExpertProfile).where(ExpertProfile.profile_confirmed_at.is_not(None),
                                                  ExpertProfile.id.not_in(member_ids or [uuid.uuid4()]))).all()
    for e in rows:
        cap = service.capacity(db, e.id, r.week_start)
        if not cap["spare_minutes"]:
            continue
        pool.append({"expert_id": str(e.id), "name": e.full_name, "capacity": cap,
                     "matched_skills": sorted(wanted & _skills(db, e.id))})
    team.sort(key=lambda c: (-(c["capacity"]["spare_minutes"] or 0), c["name"]))
    pool.sort(key=lambda c: (-len(c["matched_skills"]), -(c["capacity"]["spare_minutes"] or 0), c["name"]))
    return {"team": team, "pool": pool[:25]}


def offer(db: Session, request_id: uuid.UUID, expert_id: uuid.UUID, hours: float, actor: User,
          expires_in_hours: int | None = None, review_reason: str | None = None,
          reviewed_violation_ids: list[str] | None = None) -> AllocationReservation:
    r = get_locked(db, StaffingRequest, request_id)
    if r is None:
        raise not_found("Staffing request")
    if r.status not in OPEN:
        raise conflict("request_closed", "This staffing request is no longer open")
    service.week_or_error(r.week_start)
    minutes = round(hours * 60)
    if minutes <= 0:
        raise DomainError("invalid_hours", "Offer at least some hours", 422)
    m = db.scalar(select(ProjectMembership).where(ProjectMembership.project_id == r.project_id,
                                                  ProjectMembership.expert_id == expert_id,
                                                  ProjectMembership.status == "assigned"))
    if m is None:
        raise conflict("not_on_project", "Extra hours can only be offered to an assigned team member",
                       [Blocker("not_on_project", "Invite this expert to the project first; staffing offers add hours to an existing engagement")])
    if r.project.status == "closed":
        raise conflict("project_closed", "This project is closed")
    # Lock order everywhere: expert row, then week row (availability confirmation uses the same order). The expert
    # lock also makes integrity confirmations for this expert wait for this offer.
    get_locked(db, ExpertProfile, expert_id)
    service.lock_row(db, expert_id, r.week_start)
    m = get_locked(db, ProjectMembership, m.id)  # re-read under lock: a concurrent end_membership wins or waits
    if m.status != "assigned":
        raise conflict("not_on_project", "This expert is no longer assigned to the project")
    if db.scalar(select(AllocationReservation.id).where(
            AllocationReservation.staffing_request_id == r.id, AllocationReservation.expert_id == expert_id,
            AllocationReservation.status == "offered", AllocationReservation.expires_at > clock.now())):
        raise conflict("offer_exists", "This expert already has an open offer for this request")
    cap = service.capacity(db, expert_id, r.week_start)
    blockers = []
    if not cap["confirmed"]:
        blockers.append(Blocker("availability_unconfirmed", "The expert hasn't confirmed availability for this week; no spare capacity is assumed"))
    elif minutes > cap["spare_minutes"]:
        blockers.append(Blocker("insufficient_capacity", f"Only {cap['spare_minutes'] / 60:g}h spare after commitments and pending offers"))
    remaining = summary(db, r)["remaining_minutes"]
    if minutes > remaining:
        blockers.append(Blocker("exceeds_request", f"Only {remaining / 60:g}h of this request remain unfilled or unoffered"))
    if blockers:
        raise conflict("offer_blocked", "This offer can't be made", blockers)
    # Staffing checkpoint of the shared compliance policy service.
    from app.modules.compliance import policy as cp

    violation_ids = cp.confirmed_violation_ids(db, expert_id)
    # A reason covers only the findings ops were shown (their ids come back with the review request). Omitted ids
    # count as none reviewed, so any confirmed violation not named in the request needs its own review.
    unseen = bool(set(violation_ids) - set(reviewed_violation_ids or ()))
    decision = cp.Decision(cp.membership_findings(db, m, stage="staffing", confirmed_ids=violation_ids))
    reviewed = cp.enforce(decision, override_reason=None if unseen else review_reason,
                          message="Compliance review needed before this offer")
    expires = clock.now() + timedelta(hours=expires_in_hours or get_settings().staffing_offer_hours)
    res = AllocationReservation(staffing_request_id=r.id, membership_id=m.id, expert_id=expert_id, week_start=r.week_start,
                                minutes=minutes, status="offered", expires_at=expires, offered_by=actor.id)
    db.add(res)
    db.flush()
    e = db.get(ExpertProfile, expert_id)
    notify(db, e.user_id, "staffing_offer", f"Extra hours offered: {r.project.name}",
           f"{minutes / 60:g}h in the week of {r.week_start}. Accept or decline before {expires:%a %d %b %H:%M} UTC.", "/expert")
    audit.record(db, actor_id=actor.id, entity_type="allocation_reservation", entity_id=res.id, expert_id=expert_id,
                 action="staffing_offer_made", reason=(review_reason or "").strip() or None if reviewed else None,
                 meta={"request_id": str(r.id), "minutes": minutes, "compliance_findings": [f["code"] for f in reviewed],
                       "reviewed_violation_ids": violation_ids})
    return res


STAFFING_WORKFLOWS = ("onboarding", "staffing")


def respond(db: Session, expert: ExpertProfile, reservation_id: uuid.UUID, accept: bool, actor: User,
            declarations: list[str] | None = None, settle_expired: bool = False) -> AllocationReservation:
    """declarations: project declarations the expert confirms with this acceptance (a policy that applies to staffing
    offers, or a re-confirmation after a policy change). Anything still missing blocks the acceptance.
    settle_expired: the caller owns the transaction (a withdrawal settling the expert's offers): an offer found past
    its deadline is marked expired as part of it, instead of being committed separately and answered with 409."""
    peek = db.get(AllocationReservation, reservation_id)
    if peek is None or peek.expert_id != expert.id:
        raise not_found("Offer")
    r = get_locked(db, StaffingRequest, peek.staffing_request_id)
    # Same lock order as offers and availability confirmation (expert row, then week row); held through the
    # compliance check, so a concurrent integrity confirmation waits for this response or is seen by it.
    get_locked(db, ExpertProfile, expert.id)
    service.lock_row(db, expert.id, peek.week_start)
    m = get_locked(db, ProjectMembership, peek.membership_id)
    res = get_locked(db, AllocationReservation, reservation_id)
    if res.status != "offered":
        raise conflict("offer_closed", f"This offer is already {res.status}")
    if res.expires_at <= clock.now():
        res.status = "expired"
        from app.modules.workforce import interest

        interest.offer_answered(db, res)  # the opportunity card goes back to "interested", not a stale offer
        if settle_expired:
            return res
        db.commit()
        raise conflict("offer_expired", "This offer has expired")
    res.responded_at = clock.now()
    if not accept:
        res.status = "declined"
        notify_ops(db, "staffing_offer_declined", f"{expert.full_name} declined extra hours", r.project.name,
                   f"/ops/projects/{r.project_id}", project_id=r.project_id)
    else:
        if m is None or m.status != "assigned":
            raise conflict("not_on_project", "You are no longer on this project")
        if r.project.status == "closed" or r.status not in (*OPEN, "filled"):
            raise conflict("request_closed", "This project or staffing request is closed")
        if calendar.bounds(res.week_start)[1] <= clock.now():
            raise conflict("week_ended", "That week has already ended")
        cap = service.capacity(db, expert.id, res.week_start)
        if not cap["confirmed"]:
            raise conflict("availability_unconfirmed", "Confirm your availability for that week first",
                           [Blocker("availability_unconfirmed", "Confirm your availability for that week first")])
        free = cap["total_minutes"] - cap["committed_minutes"] - service.reserved_minutes(db, expert.id, res.week_start, exclude=res.id)
        if res.minutes > free:
            raise conflict("insufficient_capacity", "Your confirmed availability no longer covers these hours",
                           [Blocker("insufficient_capacity", f"{max(0, free) / 60:g}h free in that week")])
        # The request may need less than when this offer was made (a task-based request retargeted after its range
        # changed, or other offers accepted meanwhile): an acceptance never takes it past its target. The offer is
        # released, so the card stops offering it and its hours stop counting as pending.
        # Acceptances on different requests (and assignments of other members) hold disjoint row locks; a target check
        # reads the project's committed total, so serialise with every writer of it before reading.
        lock_project_commitments(db, r.project_id)
        s = summary(db, r)
        filled = s["accepted_minutes"] if r.mode == "incremental" else s["project_allocated_minutes"]
        if filled + res.minutes > r.minutes:
            res.status = "released"
            audit.record(db, actor_id=actor.id, entity_type="allocation_reservation", entity_id=res.id, expert_id=expert.id,
                         action="staffing_offer_released", reason="The request no longer needs these hours",
                         meta={"required_minutes": r.minutes, "filled_minutes": filled, "offer_minutes": res.minutes})
            notify_ops(db, "staffing_offer_released", f"Offer to {expert.full_name} released",
                       "The request no longer needs these hours; make a smaller offer if it still has room",
                       f"/ops/projects/{r.project_id}", project_id=r.project_id)
            from app.modules.workforce import interest

            interest.offer_answered(db, res)
            _refresh_status(db, r)
            db.commit()
            raise conflict("request_filled", "This request no longer needs these hours, so the offer was withdrawn",
                           [Blocker("request_filled", f"{max(0, r.minutes - filled) / 60:g}h of this request remain")])
        # The compliance outcome may have changed since the offer (a new project declaration, a confirmed integrity
        # finding): check again. A human-review finding passes only if ops gave a reason when making this offer.
        from app.modules.audit.models import AuditEvent
        from app.modules.compliance import policy as cp

        offer = db.execute(select(AuditEvent.reason, AuditEvent.meta).where(AuditEvent.entity_type == "allocation_reservation",
                                                                          AuditEvent.entity_id == res.id,
                                                                          AuditEvent.action == "staffing_offer_made").limit(1)).first()
        offer_reason, offer_meta = (offer[0], offer[1] or {}) if offer else (None, {})
        given = set(declarations or [])
        outstanding = cp.declared(db, "membership", m.id, cp.project_declarations(db, m.project_id, STAFFING_WORKFLOWS))
        # The offer's reason covers only the violations ops saw then; a later one blocks acceptance. Declarations ticked
        # now count for this check but are recorded only once the acceptance goes through.
        decision = cp.Decision(cp.membership_findings(db, m, stage="staffing", workflows=STAFFING_WORKFLOWS,
                                                      reviewed_violation_ids=offer_meta.get("reviewed_violation_ids") or [],
                                                      given=list(given)))
        if any(f.code == "confirmed_violation_not_reviewed" for f in decision.findings):
            # This offer can't be accepted any more: release it, so its hours return to capacity and ops can review
            # the new finding and make a fresh offer.
            res.status = "released"
            audit.record(db, actor_id=actor.id, entity_type="allocation_reservation", entity_id=res.id, expert_id=expert.id,
                         action="staffing_offer_released", reason="A new integrity violation needs review first")
            notify_ops(db, "staffing_offer_released", f"Offer to {expert.full_name} released",
                       "An integrity violation was confirmed after the offer; review it before offering again",
                       f"/ops/projects/{r.project_id}", project_id=r.project_id)
            from app.modules.workforce import interest

            interest.offer_answered(db, res)
            _refresh_status(db, r)
            db.commit()
            raise cp.policy_error(decision, "This offer needs a compliance check before it can be accepted. Contact the ops team.")
        cp.enforce(decision, override_reason=offer_reason,
                   message="This offer needs a compliance check before it can be accepted. Contact the ops team.")
        cp.record_declarations(db, actor.id, "membership", m.id, [d for d in outstanding if d.key in given])
        res.status = "accepted"
        db.add(WeeklyAllocation(membership_id=m.id, expert_id=expert.id, project_id=r.project_id, week_start=res.week_start,
                                minutes=res.minutes, kind="one_off", source_ref=f"reservation:{res.id}", state="committed"))
        db.flush()
        _refresh_status(db, r)
        notify_ops(db, "staffing_offer_accepted", f"{expert.full_name} accepted {res.minutes / 60:g}h", r.project.name,
                   f"/ops/projects/{r.project_id}", project_id=r.project_id)
    from app.modules.workforce import interest

    interest.offer_answered(db, res)
    audit.record(db, actor_id=actor.id, entity_type="allocation_reservation", entity_id=res.id, expert_id=expert.id,
                 action="staffing_offer_accepted" if accept else "staffing_offer_declined")
    return res


def set_status(db: Session, request_id: uuid.UUID, status: str, actor: User) -> StaffingRequest:
    if status not in ("closed", "cancelled"):
        raise DomainError("invalid_status", "Only closing or cancelling is allowed", 422)
    r = get_locked(db, StaffingRequest, request_id)
    if r is None:
        raise not_found("Staffing request")
    if r.status not in (*OPEN, "filled"):
        raise conflict("request_closed", f"This request is already {r.status}")
    prev, r.status = r.status, status
    for res in db.scalars(select(AllocationReservation).where(AllocationReservation.staffing_request_id == r.id,
                                                              AllocationReservation.status == "offered")).all():
        res.status = "released"
    audit.record(db, actor_id=actor.id, entity_type="staffing_request", entity_id=r.id, action=f"staffing_request_{status}",
                 from_state=prev, to_state=status)
    return r


def expire_offers(db: Session, now=None) -> int:
    rows = db.scalars(select(AllocationReservation).where(AllocationReservation.status == "offered",
                                                          AllocationReservation.expires_at <= (now or clock.now()))
                      .with_for_update(skip_locked=True, of=AllocationReservation)).all()
    from app.modules.workforce import interest

    done = 0
    for res in rows:
        if interest.locked_by_another(db, res):
            continue  # an expert is answering this opportunity right now; the next sweep (or their answer) closes it
        res.status = "expired"
        interest.offer_answered(db, res)
        done += 1
    interest.repair_lapsed_links(db)
    return done


def my_offers(db: Session, expert: ExpertProfile) -> list[dict]:
    now = clock.now()
    # Every open offer, plus recent history: an outstanding offer never drops out behind older ones.
    open_ = db.scalars(select(AllocationReservation).where(AllocationReservation.expert_id == expert.id,
                                                           AllocationReservation.status == "offered", AllocationReservation.expires_at > now)
                       .order_by(AllocationReservation.created_at.desc())).all()
    recent = db.scalars(select(AllocationReservation).where(AllocationReservation.expert_id == expert.id)
                        .order_by(AllocationReservation.created_at.desc()).limit(20)).all()
    rows = open_ + [x for x in recent if x not in open_]
    from app.modules.compliance import policy as cp

    def outstanding(x) -> list[dict]:  # what accepting this offer asks the expert to confirm
        if x not in open_:
            return []
        return [d.out() for d in cp.declared(db, "membership", x.membership_id,
                                             cp.project_declarations(db, x.request.project_id, STAFFING_WORKFLOWS))]

    return [{"id": str(x.id), "project_name": x.request.project.name, "project_id": str(x.request.project_id),
             "week_start": x.week_start.isoformat(), "minutes": x.minutes,
             "status": "expired" if x.status == "offered" and x.expires_at <= now else x.status,
             "expires_at": x.expires_at.isoformat(), "role": x.request.role, "notes": x.request.notes,
             "declarations": outstanding(x)} for x in rows]


def _offer_review(db: Session, res: AllocationReservation) -> tuple[str | None, dict]:
    """The reason and meta ops gave when making this offer (its audit event)."""
    from app.modules.audit.models import AuditEvent

    row = db.execute(select(AuditEvent.reason, AuditEvent.meta).where(AuditEvent.entity_type == "allocation_reservation",
                                                                    AuditEvent.entity_id == res.id,
                                                                    AuditEvent.action == "staffing_offer_made").limit(1)).first()
    return (row[0], row[1] or {}) if row else (None, {})


def _released_on_answer(db: Session, res: AllocationReservation) -> bool:
    """Whether accepting this offer would release it instead (an integrity violation confirmed after ops reviewed the
    expert for it); every API version does that, so the offer can never commit hours."""
    from app.modules.compliance import policy as cp

    m = db.get(ProjectMembership, res.membership_id)
    if m is None:
        return False
    _reason, meta = _offer_review(db, res)
    return any(f.code == "confirmed_violation_not_reviewed" for f in cp.membership_findings(
        db, m, stage="staffing", workflows=STAFFING_WORKFLOWS, reviewed_violation_ids=meta.get("reviewed_violation_ids") or []))


def unfit_offers(db: Session) -> list[tuple[AllocationReservation, str]]:
    """Open staffing offers an older API (during a rollback) would let be accepted past what the work still needs.
    The old API accepts any open offer without rechecking demand, and its kept admin can still change a project's
    commitments meanwhile (assigning a member with recurring hours), so:
    * "target_request": every offer on a target request. Its room depends on the project's committed minutes, which
      can change after preparation; it is released so the old API can never overfill the target. Ops make fresh offers
      once the upgraded API is back.
    * "request_filled": an incremental request's offers beyond what it still needs. Its room counts only its own
      accepted offers, which nothing else changes, so its oldest live offers are kept up to the remaining minutes.
    * "violation_not_reviewed": an offer an answer would release now (an integrity violation confirmed after ops
      reviewed the expert). It uses no budget, but it is released too: a dismissal on appeal while the older API runs
      would otherwise make it acceptable past the request's demand.
    Offers past their deadline are left out and use no budget (the sweep expires them). An offer that still needs a
    project declaration is kept: the older API takes it on the member's declarations endpoint before the expert
    accepts (that API asks every declaration of the latest project policy, including ones published only for other
    workflows; a documented rollback limitation)."""
    rows = db.scalars(select(AllocationReservation).where(AllocationReservation.status == "offered",
                                                          AllocationReservation.expires_at > clock.now())
                      .order_by(AllocationReservation.created_at, AllocationReservation.id)).all()
    out, own = [], {}
    for row in rows:
        r = db.get(StaffingRequest, row.staffing_request_id)
        if _released_on_answer(db, row):
            # Any answer releases it today, but the kept admin could dismiss the finding on appeal while the older API
            # runs, which would let it be accepted past the request's demand: settle it now (it uses no budget).
            out.append((row, "violation_not_reviewed"))
            continue
        if r.mode == "target":
            out.append((row, "target_request"))
            continue
        if r.id not in own:
            own[r.id] = _sum(db, r.id, "accepted")
        if own[r.id] + row.minutes > r.minutes:
            out.append((row, "request_filled"))
            continue
        own[r.id] += row.minutes
    return out


_RELEASE_REASONS = {"request_filled": "the request no longer needs these hours",
                    "target_request": "a target request's room can change while the older API runs",
                    "violation_not_reviewed": "an integrity violation needs review before a new offer"}


def release_unfit_offers(db: Session) -> int:
    """Release unfit_offers(), as an acceptance on the upgraded API would (audited, card back to interested)."""
    from app.modules.workforce import interest

    n = 0
    for row, why in unfit_offers(db):
        get_locked(db, StaffingRequest, row.staffing_request_id)
        get_locked(db, ProjectMembership, row.membership_id)
        res = get_locked(db, AllocationReservation, row.id)
        if res is None or res.status != "offered":
            continue
        res.status = "released"
        audit.record(db, actor_id=None, entity_type="allocation_reservation", entity_id=res.id, expert_id=res.expert_id,
                     action="staffing_offer_released",
                     reason="Released before a rollback: " + _RELEASE_REASONS[why],
                     meta={"offer_minutes": res.minutes, "why": why})
        interest.offer_answered(db, res)
        _refresh_status(db, db.get(StaffingRequest, res.staffing_request_id))
        n += 1
    return n
