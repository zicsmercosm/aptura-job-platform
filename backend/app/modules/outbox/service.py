from sqlalchemy.orm import Session

from app.modules.outbox.models import OutboxEvent


def enqueue(db: Session, topic: str, payload: dict, idempotency_key: str) -> None:
    """Add an event to the outbox. Same key twice in one logical operation is a no-op."""
    existing = db.query(OutboxEvent).filter_by(idempotency_key=idempotency_key).first()
    if existing is None:
        db.add(OutboxEvent(topic=topic, payload=payload, idempotency_key=idempotency_key))
