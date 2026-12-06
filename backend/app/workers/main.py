"""Background worker.

QUEUE_BACKEND=db : claim pending outbox rows directly (FOR UPDATE SKIP LOCKED) and process them.
QUEUE_BACKEND=sqs: a dispatcher loop publishes outbox rows to SQS; a consumer loop processes messages.
Either way: effects + processed marker commit together, so redelivery is harmless."""
import logging
import time
import traceback
import uuid
from datetime import timedelta

from sqlalchemy import select

import app.core.models_registry  # noqa: F401
from app.core import clock
from app.core.config import get_settings
from app.core.db import get_locked, SessionLocal
from app.modules.outbox.models import OutboxEvent, ProcessedEvent
from app.workers.handlers import HANDLERS

log = logging.getLogger("worker")
MAX_ATTEMPTS = 5
# A dispatched event whose lease is older than this is assumed lost (queue restart, worker killed mid-handler).
# The lease starts when a handler begins, not when a batch is claimed, so it bounds one handler run.
STALE_AFTER = timedelta(minutes=30)


def _start_lease(event_id: uuid.UUID) -> bool:
    """Take ownership of one delivery: only an event still 'dispatched' and not yet processed may run.
    Refreshing available_at restarts the stale clock, so a long batch is never reclaimed mid-way."""
    with SessionLocal() as db:
        ev = get_locked(db, OutboxEvent, event_id)
        if ev is None:
            log.warning("ignoring delivery %s with no outbox row (e.g. after a reset)", event_id)
            return False
        if ev.status != "dispatched" or db.get(ProcessedEvent, event_id):
            log.info("skipping delivery %s: event is %s", event_id, ev.status)
            return False
        ev.available_at = clock.now()
        db.commit()
        return True


def _process(event_id: uuid.UUID, topic: str, payload: dict) -> None:
    if not _start_lease(event_id):
        return
    with SessionLocal() as db:
        if db.get(ProcessedEvent, event_id):
            return
        HANDLERS[topic](db, payload)
        db.add(ProcessedEvent(event_id=event_id))
        ev = db.get(OutboxEvent, event_id)
        if ev:
            ev.status = "done"
        db.commit()


def _record_failure(event_id: uuid.UUID, error: str) -> None:
    with SessionLocal() as db:
        ev = get_locked(db, OutboxEvent, event_id)
        if ev is None:
            return
        # Checked under the row lock: only the delivery that still owns the attempt records its failure. If another
        # delivery already succeeded, or stale recovery already took the event back (and charged the attempt), skip.
        if ev.status != "dispatched" or db.get(ProcessedEvent, event_id):
            return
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
        for e in rows:
            e.status, e.available_at = "dispatched", clock.now()
        db.commit()
    for event_id, topic, payload in claimed:
        try:
            _process(event_id, topic, payload)
        except Exception:
            log.exception("handler failed for %s", topic)
            _record_failure(event_id, traceback.format_exc())
    return len(claimed)


def dispatch_to_sqs_once(batch: int = 50) -> int:
    from app.integrations.queue import get_queue

    q = get_queue()
    with SessionLocal() as db:
        rows = db.scalars(
            select(OutboxEvent).where(OutboxEvent.status == "pending", OutboxEvent.available_at <= clock.now())
            .limit(batch).with_for_update(skip_locked=True)
        ).all()
        for e in rows:
            q.publish(str(e.id), e.topic, e.payload)
            e.status, e.available_at = "dispatched", clock.now()
        db.commit()
        return len(rows)


def requeue_stale_once() -> int:
    """Recover events whose delivery was lost (queue restart, worker crash mid-handler).
    Each recovery charges an attempt, so a job that keeps killing its worker still ends in 'failed' after
    MAX_ATTEMPTS instead of looping. A late duplicate is harmless: the processed_events marker makes it a no-op."""
    with SessionLocal() as db:
        rows = db.scalars(
            select(OutboxEvent).where(OutboxEvent.status == "dispatched", OutboxEvent.available_at <= clock.now() - STALE_AFTER)
            .with_for_update(skip_locked=True)
        ).all()
        for e in rows:
            if db.get(ProcessedEvent, e.id):
                e.status = "done"
                continue
            log.warning("recovering stale event %s (%s), attempt %d", e.id, e.topic, e.attempts + 1)
            _charge_attempt(db, e, f"No result within {STALE_AFTER} of dispatch; delivery presumed lost.")
        db.commit()
        return len(rows)


def consume_sqs_once() -> int:
    from app.integrations.queue import get_queue

    q = get_queue()
    msgs = q.receive(wait_seconds=2)
    for m in msgs:
        try:
            _process(uuid.UUID(m.event_id), m.topic, m.payload)
            q.ack(m)
        except Exception:
            log.exception("handler failed for %s", m.topic)
            _record_failure(uuid.UUID(m.event_id), traceback.format_exc())
            q.ack(m)  # retry is driven by the outbox row's backoff, not SQS redelivery
    return len(msgs)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    backend = get_settings().queue_backend
    log.info("worker started (queue_backend=%s, ai_provider=%s)", backend, get_settings().ai_provider)
    while True:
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
