"""Transactional outbox: события в транзакции, доставка at-least-once, повторы и DLQ.

События создаются в той же транзакции, что и доменное изменение (финализация
выходного теста). Воркер захватывает события с арендой (lease), доставляет их
во внешний канал (console: JSONL-файл уведомлений), при ошибке повторяет с
экспоненциальной задержкой и после исчерпания попыток помещает событие в DLQ.
Доставка at-least-once: при сбое между внешним эффектом и коммитом возможно
повторное уведомление, потребитель различает доставки по idempotency_key.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import DomainError
from ..models import NotificationDelivery, OutboxEvent
from ..timeutils import as_utc, isoformat_utc, utcnow
from .metrics import registry

logger = logging.getLogger(__name__)

EVENT_FINAL_TEST_COMPLETED = "final_test_completed"
OUTBOX_STATES = ("pending", "processing", "delivered", "dlq")

_notification_log_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Создание событий (в транзакции доменного изменения)
# ---------------------------------------------------------------------------


def enqueue_event(
    db: Session,
    *,
    event_type: str,
    idempotency_key: str,
    payload: dict[str, Any],
    aggregate_type: str | None = None,
    aggregate_id: int | None = None,
    max_attempts: int | None = None,
) -> OutboxEvent:
    settings = get_settings()
    now = utcnow()
    event = OutboxEvent(
        event_type=event_type,
        idempotency_key=idempotency_key,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        state="pending",
        attempts=0,
        max_attempts=max_attempts or settings.outbox_max_attempts,
        next_attempt_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(event)
    registry.inc("adaptive_reading_outbox_events_total", {"event_type": event_type})
    return event


def enqueue_final_test_completed(
    db: Session, run: Any, *, user_login: str
) -> OutboxEvent:
    """Создаёт событие о завершении выходного теста (вызывается до commit)."""

    payload = {
        "run_id": run.id,
        "run_no": run.run_no,
        "user_id": run.user_id,
        "user_login": user_login,
        "chapter_id": run.chapter_id,
        "correct_count": run.correct_count,
        "total_count": run.total_count,
        "correct_ratio": run.correct_ratio or 0.0,
        "timed_out": bool(run.timed_out),
        "completed_at": isoformat_utc(run.completed_at),
    }
    return enqueue_event(
        db,
        event_type=EVENT_FINAL_TEST_COMPLETED,
        idempotency_key=f"final_test_completed:run:{run.id}",
        payload=payload,
        aggregate_type="final_run",
        aggregate_id=run.id,
    )


# ---------------------------------------------------------------------------
# Захват событий: восстановление аренды и пакетный захват
# ---------------------------------------------------------------------------


def recover_expired_leases(db: Session, now: datetime | None = None) -> int:
    """Возвращает события с истёкшей арендой в очередь или в DLQ."""

    now = now or utcnow()
    events = db.scalars(
        select(OutboxEvent).where(
            OutboxEvent.state == "processing",
            OutboxEvent.lease_expires_at.is_not(None),
            OutboxEvent.lease_expires_at <= now,
        )
    ).all()
    for event in events:
        event.lease_expires_at = None
        event.updated_at = now
        if event.attempts >= event.max_attempts:
            event.state = "dlq"
            event.last_error = "Аренда истекла: воркер не завершил обработку"
        else:
            event.state = "pending"
            event.next_attempt_at = now
    if events:
        db.commit()
    return len(events)


def claim_batch(db: Session, limit: int, now: datetime | None = None) -> list[OutboxEvent]:
    """Захватывает до limit готовых событий, увеличивая счётчик попыток."""

    now = now or utcnow()
    lease_until = now + timedelta(seconds=get_settings().outbox_lease_seconds)
    candidate_ids = db.scalars(
        select(OutboxEvent.id)
        .where(
            OutboxEvent.state == "pending",
            OutboxEvent.next_attempt_at <= now,
            OutboxEvent.attempts < OutboxEvent.max_attempts,
        )
        .order_by(OutboxEvent.id)
        .limit(limit)
    ).all()
    claimed_ids: list[int] = []
    for event_id in candidate_ids:
        result = db.execute(
            update(OutboxEvent)
            .where(
                OutboxEvent.id == event_id,
                OutboxEvent.state == "pending",
                OutboxEvent.next_attempt_at <= now,
                OutboxEvent.attempts < OutboxEvent.max_attempts,
            )
            .values(
                state="processing",
                attempts=OutboxEvent.attempts + 1,
                lease_expires_at=lease_until,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            claimed_ids.append(event_id)
    db.commit()
    if not claimed_ids:
        return []
    events = db.scalars(
        select(OutboxEvent)
        .where(OutboxEvent.id.in_(claimed_ids))
        .order_by(OutboxEvent.id)
        .execution_options(populate_existing=True)
    ).all()
    return list(events)


def backoff_delay(attempt: int) -> int:
    settings = get_settings()
    delay = settings.outbox_retry_base_seconds * (2 ** max(0, attempt - 1))
    return min(delay, settings.outbox_retry_max_seconds)


# ---------------------------------------------------------------------------
# Доставка и обработка ошибок
# ---------------------------------------------------------------------------


def _write_notification_file(notification: dict[str, Any]) -> None:
    path = Path(get_settings().notifications_log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(notification, ensure_ascii=False, default=str)
    with _notification_log_lock:
        with path.open("a", encoding="utf-8") as file:
            file.write(line + "\n")


def deliver_event(event: OutboxEvent, *, now: datetime | None = None) -> dict[str, Any]:
    """Доставляет событие в канал console: запись JSONL и сообщение в лог."""

    now = now or utcnow()
    payload = event.payload or {}
    notification = {
        "event_id": event.id,
        "event_type": event.event_type,
        "idempotency_key": event.idempotency_key,
        "attempt": event.attempts,
        "message_id": uuid.uuid4().hex,
        "channel": "console",
        "recipient": payload.get("user_login"),
        "created_at": now.isoformat(),
        "payload": payload,
    }
    _write_notification_file(notification)
    logger.info(
        "Уведомление %s доставлено: %s -> %s",
        notification["message_id"],
        event.event_type,
        notification["recipient"],
    )
    return notification


def _register_failure(db: Session, event: OutboxEvent, error_text: str, now: datetime) -> None:
    error_text = (error_text or "unknown error")[:2000]
    event.last_error = error_text
    event.lease_expires_at = None
    event.updated_at = now
    payload = event.payload or {}
    db.add(
        NotificationDelivery(
            outbox_event_id=event.id,
            attempt=event.attempts,
            channel="console",
            recipient=payload.get("user_login"),
            status="failed",
            message_id=None,
            error=error_text,
            created_at=now,
            delivered_at=None,
        )
    )
    if event.attempts >= event.max_attempts:
        event.state = "dlq"
        event.next_attempt_at = now
    else:
        event.state = "pending"
        event.next_attempt_at = now + timedelta(seconds=backoff_delay(event.attempts))
    db.commit()
    registry.inc("adaptive_reading_notifications_total", {"result": "failed"})


def _mark_delivered_without_resend(
    db: Session, event: OutboxEvent, delivery: NotificationDelivery, now: datetime
) -> None:
    event.state = "delivered"
    event.delivered_at = event.delivered_at or delivery.delivered_at or now
    event.lease_expires_at = None
    event.updated_at = now
    db.commit()


def _process_claimed_event(
    db: Session, event: OutboxEvent, summary: dict[str, int], now: datetime | None = None
) -> None:
    now = now or utcnow()
    existing = db.scalars(
        select(NotificationDelivery).where(
            NotificationDelivery.outbox_event_id == event.id,
            NotificationDelivery.status == "sent",
        )
    ).first()
    if existing is not None:
        _mark_delivered_without_resend(db, event, existing, now)
        summary["duplicate"] += 1
        summary["delivered"] += 1
        return
    try:
        notification = deliver_event(event, now=now)
    except Exception as exc:  # noqa: BLE001 - любая ошибка канала ведёт к повтору/DLQ
        _register_failure(db, event, str(exc), now)
        summary["failed"] += 1
        if event.state == "dlq":
            summary["dead_lettered"] += 1
        return

    event.state = "delivered"
    event.delivered_at = now
    event.lease_expires_at = None
    event.last_error = None
    event.updated_at = now
    db.add(
        NotificationDelivery(
            outbox_event_id=event.id,
            attempt=event.attempts,
            channel=notification["channel"],
            recipient=notification["recipient"],
            status="sent",
            message_id=notification["message_id"],
            error=None,
            created_at=now,
            delivered_at=now,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        # Успешная доставка уже зафиксирована (например, после истечения аренды).
        db.rollback()
        fresh = db.get(OutboxEvent, event.id)
        if fresh is not None:
            fresh.state = "delivered"
            fresh.delivered_at = fresh.delivered_at or now
            fresh.lease_expires_at = None
            fresh.updated_at = now
            db.commit()
        summary["duplicate"] += 1
        summary["delivered"] += 1
        return
    registry.inc("adaptive_reading_notifications_total", {"result": "sent"})
    summary["delivered"] += 1


def process_queue(
    db: Session, *, limit: int | None = None, now: datetime | None = None
) -> dict[str, int]:
    """Один проход воркера: восстановление аренд, захват и обработка пакета."""

    settings = get_settings()
    now = now or utcnow()
    batch_size = limit or settings.outbox_batch_size
    recovered = recover_expired_leases(db, now)
    events = claim_batch(db, batch_size, now)
    summary = {
        "recovered": recovered,
        "claimed": len(events),
        "delivered": 0,
        "duplicate": 0,
        "failed": 0,
        "dead_lettered": 0,
    }
    for event in events:
        _process_claimed_event(db, event, summary, now)
    return summary


# ---------------------------------------------------------------------------
# Ручные операции администратора и статистика
# ---------------------------------------------------------------------------


def retry_dlq_event(db: Session, event_id: int) -> OutboxEvent:
    event = db.get(OutboxEvent, event_id)
    if event is None:
        raise DomainError(404, "Событие очереди не найдено")
    if event.state != "dlq":
        raise DomainError(409, "Повторить можно только событие из DLQ")
    now = utcnow()
    event.state = "pending"
    event.attempts = 0
    event.next_attempt_at = now
    event.lease_expires_at = None
    event.last_error = None
    event.updated_at = now
    db.commit()
    db.refresh(event)
    return event


def queue_stats(db: Session, *, now: datetime | None = None) -> dict[str, Any]:
    settings = get_settings()
    now = now or utcnow()
    rows = db.execute(
        select(OutboxEvent.state, func.count(OutboxEvent.id)).group_by(OutboxEvent.state)
    ).all()
    counts: dict[str, int] = {state: 0 for state in OUTBOX_STATES}
    for state, count in rows:
        counts[str(state)] = int(count)
    oldest = db.scalar(
        select(func.min(OutboxEvent.created_at)).where(
            OutboxEvent.state.in_(("pending", "processing"))
        )
    )
    oldest_age = max(0.0, (now - as_utc(oldest)).total_seconds()) if oldest else 0.0
    pending = counts["pending"]
    processing = counts["processing"]
    return {
        "pending": pending,
        "processing": processing,
        "delivered": counts["delivered"],
        "dlq": counts["dlq"],
        "backlog": pending + processing,
        "oldest_age_seconds": round(oldest_age, 2),
        "max_age_seconds": settings.slo_outbox_max_age_seconds,
        "max_attempts": settings.outbox_max_attempts,
    }


def serialize_delivery(delivery: NotificationDelivery) -> dict[str, Any]:
    return {
        "id": delivery.id,
        "attempt": delivery.attempt,
        "channel": delivery.channel,
        "recipient": delivery.recipient,
        "status": delivery.status,
        "message_id": delivery.message_id,
        "error": delivery.error,
        "created_at": isoformat_utc(delivery.created_at),
        "delivered_at": isoformat_utc(delivery.delivered_at),
    }


def serialize_event(event: OutboxEvent, *, with_deliveries: bool = True) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": event.id,
        "event_type": event.event_type,
        "idempotency_key": event.idempotency_key,
        "aggregate_type": event.aggregate_type,
        "aggregate_id": event.aggregate_id,
        "payload": event.payload,
        "state": event.state,
        "attempts": event.attempts,
        "max_attempts": event.max_attempts,
        "next_attempt_at": isoformat_utc(event.next_attempt_at),
        "lease_expires_at": isoformat_utc(event.lease_expires_at),
        "last_error": event.last_error,
        "created_at": isoformat_utc(event.created_at),
        "updated_at": isoformat_utc(event.updated_at),
        "delivered_at": isoformat_utc(event.delivered_at),
    }
    if with_deliveries:
        payload["deliveries"] = [serialize_delivery(item) for item in event.deliveries]
    return payload


def list_events(db: Session, *, limit: int = 50) -> list[OutboxEvent]:
    events = db.scalars(
        select(OutboxEvent).order_by(OutboxEvent.id.desc()).limit(limit)
    ).all()
    return list(events)
