"""Background worker.

QUEUE_BACKEND=db : claim pending outbox rows directly (FOR UPDATE SKIP LOCKED) and process them.
QUEUE_BACKEND=sqs: a dispatcher loop publishes outbox rows to SQS; a consumer loop processes messages.
Either way: effects + processed marker commit together, so redelivery is harmless."""
import logging
import time
import traceback
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select

import app.core.models_registry  # noqa: F401
from app.core import clock
from app.core.config import get_settings
from app.core.db import get_locked, SessionLocal
from app.modules.audit import service as audit
from app.modules.outbox.models import OutboxEvent, ProcessedEvent
from app.workers.handlers import HANDLERS, WrongWorker

log = logging.getLogger("worker")
MAX_ATTEMPTS = 5
# Status flow: pending -> dispatched (claimed, or published to SQS) -> running (a handler holds the lease) -> done/failed.
# A 'running' event older than this is assumed to have crashed its worker and is charged an attempt; a 'dispatched'
# event older than this was never picked up (lost message, queue outage) and is re-queued without charge.
STALE_AFTER = timedelta(minutes=30)
RELEASE_BACKOFF = timedelta(seconds=30)  # before retrying an event whose lease could not be taken
WRONG_WORKER_BACKOFF = timedelta(minutes=5)  # before offering an event this worker can't run to another worker
WRONG_WORKER_GIVE_UP = timedelta(hours=24)  # then a never-compatible event is failed rather than offered forever


def _start_lease(event_id: uuid.UUID) -> int | None:
    """Take ownership of one delivery. Returns the lease token (the attempt number at lease time), or None if
    this delivery must not run: no outbox row (e.g. after a reset), already processed, or another delivery
    already holds the lease (a duplicate SQS message) or the event was taken back by stale recovery."""
    with SessionLocal() as db:
        # skip_locked: if a handler holds the row, this delivery is a duplicate; drop it at once instead of
        # waiting behind a slow AI call (and stalling the rest of this consumer's batch).
        ev = db.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id).with_for_update(skip_locked=True))
        if ev is None:
            log.info("ignoring delivery %s: no outbox row (e.g. after a reset) or another delivery holds it", event_id)
            return None
        if ev.status != "dispatched" or db.get(ProcessedEvent, event_id):
            log.info("skipping delivery %s: event is %s", event_id, ev.status)
            return None
        ev.status, ev.available_at = "running", clock.now()
        token = ev.attempts
        db.commit()
        return token


def _deliver(event_id: uuid.UUID, topic: str, payload: dict) -> None:
    """Run one delivery under a lease; a failure is recorded only against the lease this delivery holds."""
    token = _start_lease(event_id)
    if token is None:
        return
    handler_started = False
    try:
        with SessionLocal() as db:
            # Hold the outbox row lock for the whole handler transaction. Every path that touches an event locks
            # the outbox row before any domain row, so the stale sweep and a live handler can't deadlock; the
            # sweep skips locked rows, so a handler that is still alive is never reclaimed under it.
            # Blocking lock (not skip_locked): the only other holder can be a duplicate's brief lease check,
            # and skipping here would leave our own lease unprocessed.
            ev = db.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id).with_for_update()
                           .execution_options(populate_existing=True))
            if ev is None or ev.status != "running" or ev.attempts != token or db.get(ProcessedEvent, event_id):
                log.warning("discarding delivery of %s: lease superseded", event_id)
                return
            handler_started = True
            HANDLERS[topic](db, payload)
            db.add(ProcessedEvent(event_id=event_id))
            ev.status = "done"
            db.commit()
    except WrongWorker as exc:
        # Not the event's fault (e.g. a worker still on the old embedding space during a switch): give it back
        # uncharged so a compatible worker can take it, and leave the reason visible on the outbox row.
        log.warning("handing back %s: %s", event_id, exc)
        _hand_back(event_id, token, str(exc))
    except Exception as exc:
        if not handler_started:  # infrastructure failure before the handler ran: not the event's fault
            log.exception("delivery %s failed before its handler ran; releasing the lease uncharged", event_id)
            _release_lease(event_id, token)
            return
        log.exception("handler failed for %s", topic)
        _record_failure(event_id, token, traceback.format_exc(), usage=getattr(exc, "usage", None))


def _release_lease(event_id: uuid.UUID, token: int) -> None:
    """Return a lease whose handler never started to pending after a backoff, without charging an attempt.
    Only the matching lease is released; if this fails too, the stale sweep reclaims the row."""
    try:
        with SessionLocal() as db:
            ev = get_locked(db, OutboxEvent, event_id)
            if ev is not None and ev.status == "running" and ev.attempts == token and not db.get(ProcessedEvent, event_id):
                ev.status, ev.available_at = "pending", clock.now() + RELEASE_BACKOFF
                db.commit()
    except Exception:
        log.exception("could not release the lease on %s; the stale sweep will reclaim it", event_id)


USAGE_KEYS = ("model", "upstream", "prompt_tokens", "completion_tokens", "cost_usd", "latency_ms")


def _hand_back(event_id: uuid.UUID, token: int, note: str) -> None:
    """Return an event no compatible worker has taken yet, uncharged. If an incompatible worker gets it again more
    than WRONG_WORKER_GIVE_UP after its first hand-back, it is failed (dead-lettered, visible to ops) instead: its
    target is presumably retired, and it must not cycle forever."""
    with SessionLocal() as db:
        ev = get_locked(db, OutboxEvent, event_id)
        if ev is None or ev.status != "running" or ev.attempts != token or db.get(ProcessedEvent, event_id):
            return
        ev.last_error = note[-2000:]
        # Measured from the first hand-back, not from enqueue, so a queue backlog doesn't count against the event.
        first = ev.payload.get("_first_handed_back_at")
        if first is None:
            ev.payload = {**ev.payload, "_first_handed_back_at": clock.now().isoformat()}
        if first is not None and clock.now() - datetime.fromisoformat(first) > WRONG_WORKER_GIVE_UP:
            ev.status = "failed"
            ev.last_error = f"No compatible worker within {WRONG_WORKER_GIVE_UP}: {note}"[-2000:]
        else:
            ev.status, ev.available_at = "pending", clock.now() + WRONG_WORKER_BACKOFF
        db.commit()


def _record_failure(event_id: uuid.UUID, token: int, error: str, usage: dict | None = None) -> None:
    with SessionLocal() as db:
        ev = get_locked(db, OutboxEvent, event_id)
        if ev is None:
            return
        # Checked under the row lock: only the delivery holding the current lease records its failure. Stale
        # recovery or a newer lease changes status/attempts, so a superseded delivery's failure is dropped.
        if ev.status != "running" or ev.attempts != token or db.get(ProcessedEvent, event_id):
            return
        if usage:  # a billed call whose result was rejected: keep its usage per attempt (last_error is overwritten)
            audit.record(db, actor_id=None, entity_type="outbox_event", entity_id=ev.id, action="ai_call_failed",
                         meta={"topic": ev.topic, "attempt": ev.attempts + 1, **{k: usage.get(k) for k in USAGE_KEYS if usage.get(k) is not None}})
        _charge_attempt(db, ev, error)
        db.commit()


def _charge_attempt(db, ev: OutboxEvent, error: str) -> None:
    ev.attempts += 1
    ev.last_error = error[-2000:]
    if ev.attempts >= MAX_ATTEMPTS:
        ev.status = "failed"  # dead-lettered: visible on the ops dashboard
        _mark_domain_failure(db, ev)
    else:
        ev.status = "pending"
        ev.available_at = clock.now() + timedelta(seconds=5 * 2 ** ev.attempts)


def _mark_domain_failure(db, ev: OutboxEvent) -> None:
    """Make permanent processing failures visible and retryable on the domain object itself."""
    from app.modules.assessments.models import AssessmentAttempt
    from app.modules.experts.models import ExpertDocument

    if ev.topic == "cv.uploaded":
        doc = db.get(ExpertDocument, ev.payload["document_id"])
        if doc:
            doc.processing_status, doc.processing_error = "failed", "Automatic processing failed. Retry, or complete the profile manually."
    elif ev.topic == "attempt.submitted":
        a = db.get(AssessmentAttempt, ev.payload["attempt_id"])
        if a and a.status == "grading":
            a.status = "awaiting_review"
            a.grading_source = "manual"


def run_db_once(batch: int = 10) -> int:
    """Claim and process due outbox events. Returns the number processed (used by tests too)."""
    with SessionLocal() as db:
        rows = db.scalars(
            select(OutboxEvent).where(OutboxEvent.status == "pending", OutboxEvent.available_at <= clock.now())
            .order_by(OutboxEvent.created_at).limit(batch).with_for_update(skip_locked=True)
        ).all()
        claimed = [(e.id, e.topic, e.payload) for e in rows]
        claimed_at = clock.now()
        for e in rows:
            e.status, e.available_at = "dispatched", claimed_at
        db.commit()
    processed = 0
    for event_id, topic, payload in claimed:
        try:
            _deliver(event_id, topic, payload)
            processed += 1
        except Exception:  # e.g. a DB error taking the lease: don't strand the rest of the batch
            log.exception("delivery %s failed outside its handler; continuing with the batch", event_id)
            _release_unstarted(event_id, claimed_at)
    # Events that could not be delivered are not counted, so a drain loop stops instead of spinning on them.
    return processed


def _release_unstarted(event_id: uuid.UUID, claimed_at: datetime) -> None:
    """Best effort: hand a claimed event that never got its lease back to polling, free of charge but after a
    backoff, so a persistent failure isn't retried in a tight loop. Only our own claim is released: a row the
    stale sweep requeued and another worker re-claimed carries a different claim time.
    If this fails too, the stale sweep requeues it (dispatched rows are requeued without an attempt)."""
    try:
        with SessionLocal() as db:
            ev = db.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id).with_for_update(skip_locked=True))
            if ev is not None and ev.status == "dispatched" and ev.available_at == claimed_at:
                ev.status, ev.available_at = "pending", clock.now() + RELEASE_BACKOFF
                db.commit()
    except Exception:
        log.exception("could not release %s; the stale sweep will requeue it", event_id)


def dispatch_to_sqs_once(batch: int = 50) -> int:
    from app.integrations.queue import get_queue

    q = get_queue()
    with SessionLocal() as db:
        rows = db.scalars(
            select(OutboxEvent).where(OutboxEvent.status == "pending", OutboxEvent.available_at <= clock.now())
            .limit(batch).with_for_update(skip_locked=True)
        ).all()
        now = clock.now()
        batch_rows = [(e.id, e.topic, e.payload) for e in rows]
        for e in rows:
            e.status, e.available_at = "dispatched", now
        db.commit()  # before publishing, so a consumer never sees a message whose row still reads 'pending'
    for event_id, topic, payload in batch_rows:
        try:
            q.publish(str(event_id), topic, payload)
        except Exception:
            log.exception("publish failed for %s; returning it to pending", event_id)
            with SessionLocal() as db:
                ev = get_locked(db, OutboxEvent, event_id)
                # Only undo this dispatch: a newer dispatch (after stale recovery) has a later available_at.
                if ev is not None and ev.status == "dispatched" and ev.available_at == now:
                    ev.status = "pending"
                db.commit()
    return len(batch_rows)


def requeue_stale_once() -> int:
    """Recover events whose delivery was lost.
    - 'running' past STALE_AFTER: the handler's worker died mid-run. Charge an attempt, so a job that keeps
      killing its worker still ends in 'failed' after MAX_ATTEMPTS instead of looping.
    - 'dispatched' past STALE_AFTER: no handler ever started (lost message, queue outage). Re-queue without
      charging, so queue delays alone never use up the retry budget.
    A late duplicate is harmless: the processed_events marker makes it a no-op."""
    with SessionLocal() as db:
        rows = db.scalars(
            select(OutboxEvent).where(OutboxEvent.status.in_(("dispatched", "running")),
                                      OutboxEvent.available_at <= clock.now() - STALE_AFTER)
            .with_for_update(skip_locked=True)
        ).all()
        for e in rows:
            if db.get(ProcessedEvent, e.id):
                e.status = "done"
            elif e.status == "running":
                log.warning("handler for %s (%s) did not finish; charging attempt %d", e.id, e.topic, e.attempts + 1)
                _charge_attempt(db, e, f"Handler did not finish within {STALE_AFTER}; worker presumed lost.")
            else:
                log.warning("re-queueing undelivered event %s (%s)", e.id, e.topic)
                e.status, e.available_at = "pending", clock.now()
        db.commit()
        return len(rows)


def consume_sqs_once() -> int:
    from app.integrations.queue import get_queue

    q = get_queue()
    msgs = q.receive(wait_seconds=2)
    for m in msgs:
        _deliver(uuid.UUID(m.event_id), m.topic, m.payload)
        q.ack(m)  # retry is driven by the outbox row's backoff, not SQS redelivery
    return len(msgs)


SCHEDULE_EVERY_SECONDS = 60


def _run_scheduler() -> None:
    """Recurring workforce jobs (availability prompts, rollover, profile refresh, offer expiry). Idempotent, so
    several workers (or EventBridge in AWS) running it is harmless."""
    from app.modules.workforce.scheduler import run_due

    try:
        with SessionLocal() as db:
            ran = run_due(db)
            db.commit()
        for r in ran:
            log.info("scheduled job %s: %s", r["job"], r["result"])
    except Exception:
        log.exception("scheduler run failed; will retry next interval")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    backend = get_settings().queue_backend
    log.info("worker started (queue_backend=%s, llm=%s, embeddings=%s)", backend, get_settings().resolved_llm_provider,
             get_settings().resolved_embedding_provider)
    last_schedule = 0.0
    while True:
        if time.monotonic() - last_schedule >= SCHEDULE_EVERY_SECONDS:
            last_schedule = time.monotonic()
            _run_scheduler()
        try:
            requeue_stale_once()
            if backend == "sqs":
                n = dispatch_to_sqs_once() + consume_sqs_once()
            else:
                n = run_db_once()
        except Exception:
            log.exception("worker loop error")
            n = 0
        if n == 0:
            time.sleep(1)


if __name__ == "__main__":
    main()
