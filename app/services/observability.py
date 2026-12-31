"""Долговременные SLI-бакеты, расчёт SLO, бюджета ошибок и бизнес-метрик."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import (
    BlockAttempt,
    Chapter,
    FinalRun,
    NotificationDelivery,
    OutboxEvent,
    SliMinuteBucket,
    User,
)
from ..timeutils import as_utc, isoformat_utc, utcnow
from .cache import get_cache
from .metrics import registry, render_gauge_lines
from .outbox import queue_stats

logger = logging.getLogger(__name__)

_COUNTED_SKIP_PATHS = ("/metrics",)


def should_record_request(path: str) -> bool:
    if path in _COUNTED_SKIP_PATHS:
        return False
    return not path.startswith("/static/")


def _increment_bucket(bucket: SliMinuteBucket, status_code: int, duration_ms: float) -> None:
    bucket.requests_total = (bucket.requests_total or 0) + 1
    if status_code >= 500:
        bucket.errors_5xx = (bucket.errors_5xx or 0) + 1
    elif status_code >= 400:
        bucket.client_errors_4xx = (bucket.client_errors_4xx or 0) + 1
    if duration_ms <= 100:
        bucket.latency_le_100_ms = (bucket.latency_le_100_ms or 0) + 1
    if duration_ms <= 300:
        bucket.latency_le_300_ms = (bucket.latency_le_300_ms or 0) + 1
    if duration_ms <= 1000:
        bucket.latency_le_1000_ms = (bucket.latency_le_1000_ms or 0) + 1
    if duration_ms > 1000:
        bucket.latency_gt_1000_ms = (bucket.latency_gt_1000_ms or 0) + 1


def record_request_bucket(
    db: Session,
    status_code: int,
    duration_ms: float,
    *,
    now: datetime | None = None,
) -> None:
    """Инкрементирует минутный SLI-бакет (upsert с повтором при гонке вставки)."""

    now = now or utcnow()
    bucket_start = now.replace(second=0, microsecond=0)
    for _ in range(2):
        bucket = db.scalars(
            select(SliMinuteBucket).where(SliMinuteBucket.bucket_start == bucket_start)
        ).first()
        if bucket is None:
            bucket = SliMinuteBucket(bucket_start=bucket_start)
            db.add(bucket)
        _increment_bucket(bucket, status_code, duration_ms)
        try:
            db.commit()
            return
        except IntegrityError:
            db.rollback()


def record_request_in_new_session(status_code: int, duration_ms: float) -> None:
    """Пишет минутный бакет в отдельной сессии; ошибки не ломают запрос."""

    from ..database import get_session_factory

    try:
        with get_session_factory()() as session:
            record_request_bucket(session, status_code, duration_ms)
    except Exception:  # noqa: BLE001 - наблюдаемость не должна ронять запрос
        logger.debug("Не удалось записать минутный SLI-бакет", exc_info=True)


def prune_sli_buckets(db: Session, *, now: datetime | None = None) -> int:
    settings = get_settings()
    cutoff = (now or utcnow()) - timedelta(days=settings.sli_retention_days)
    result = db.execute(delete(SliMinuteBucket).where(SliMinuteBucket.bucket_start < cutoff))
    db.commit()
    return int(result.rowcount or 0)


def _count(db: Session, model: Any, *where: Any) -> int:
    return int(db.scalar(select(func.count(model.id)).where(*where)) or 0)


def _distinct_users(db: Session, column: Any, *where: Any) -> int:
    return int(db.scalar(select(func.count(func.distinct(column))).where(*where)) or 0)


def _slo_block(value: float, target: float, *, met: bool) -> dict[str, Any]:
    return {"sli": round(value, 6), "target": target, "met": met}


def build_observability_report(db: Session, *, now: datetime | None = None) -> dict[str, Any]:
    settings = get_settings()
    now = now or utcnow()
    window_start = now - timedelta(days=settings.slo_window_days)
    window_minutes = settings.slo_window_days * 24 * 60

    buckets = db.scalars(
        select(SliMinuteBucket).where(SliMinuteBucket.bucket_start >= window_start)
    ).all()
    total_requests = sum(int(item.requests_total or 0) for item in buckets)
    errors_5xx = sum(int(item.errors_5xx or 0) for item in buckets)
    client_errors = sum(int(item.client_errors_4xx or 0) for item in buckets)
    le_100 = sum(int(item.latency_le_100_ms or 0) for item in buckets)
    le_300 = sum(int(item.latency_le_300_ms or 0) for item in buckets)
    le_1000 = sum(int(item.latency_le_1000_ms or 0) for item in buckets)
    gt_1000 = sum(int(item.latency_gt_1000_ms or 0) for item in buckets)

    availability_sli = 1.0 if total_requests == 0 else 1.0 - errors_5xx / total_requests
    availability_met = availability_sli >= settings.slo_availability_target

    latency_sli = 1.0 if total_requests == 0 else le_300 / total_requests
    if total_requests == 0:
        p99_upper_ms = 0
    else:
        needed = settings.slo_latency_target * total_requests
        if le_100 >= needed:
            p99_upper_ms = 100
        elif le_300 >= needed:
            p99_upper_ms = 300
        elif le_1000 >= needed:
            p99_upper_ms = 1000
        else:
            p99_upper_ms = 1001
    latency_met = latency_sli >= settings.slo_latency_target

    budget_minutes_total = (1.0 - settings.slo_availability_target) * window_minutes
    bad_minutes = sum(1 for item in buckets if int(item.errors_5xx or 0) > 0)
    remaining_minutes = max(0.0, budget_minutes_total - bad_minutes)
    consumed_percent = (
        min(100.0, bad_minutes / budget_minutes_total * 100.0)
        if budget_minutes_total > 0
        else 0.0
    )
    allowed_failures = (1.0 - settings.slo_availability_target) * total_requests
    error_budget = {
        "window_days": settings.slo_window_days,
        "budget_minutes_total": round(budget_minutes_total, 2),
        "bad_minutes": bad_minutes,
        "remaining_minutes": round(remaining_minutes, 2),
        "consumed_percent": round(consumed_percent, 2),
        "allowed_failures": round(allowed_failures, 2),
        "failures_used": errors_5xx,
        "remaining_failures": round(allowed_failures - errors_5xx, 2),
        "exhausted": remaining_minutes <= 0,
    }

    delivery_rows = db.execute(
        select(
            NotificationDelivery.status,
            NotificationDelivery.delivered_at,
            OutboxEvent.created_at,
        )
        .join(OutboxEvent, NotificationDelivery.outbox_event_id == OutboxEvent.id)
        .where(NotificationDelivery.created_at >= window_start)
    ).all()
    sent_rows = [row for row in delivery_rows if row.status == "sent"]
    failed_rows = len(delivery_rows) - len(sent_rows)
    attempts_total = len(delivery_rows)
    delivery_success = 1.0 if attempts_total == 0 else len(sent_rows) / attempts_total
    within = 0
    for row in sent_rows:
        if row.delivered_at is not None and row.created_at is not None:
            delta = (as_utc(row.delivered_at) - as_utc(row.created_at)).total_seconds()
            if delta <= settings.slo_delivery_within_seconds:
                within += 1
    delivery_within_rate = 1.0 if not sent_rows else within / len(sent_rows)
    delivery_success_met = delivery_success >= settings.slo_delivery_success_target
    delivery_within_met = delivery_within_rate >= settings.slo_delivery_success_target

    stats = queue_stats(db, now=now)
    outbox_fresh = (
        stats["backlog"] == 0
        or stats["oldest_age_seconds"] <= settings.slo_outbox_max_age_seconds
    )

    users_total = _count(db, User, User.is_admin.is_(False))
    users_window = _count(
        db, User, User.is_admin.is_(False), User.created_at >= window_start
    )
    attempts_total_blocks = _count(db, BlockAttempt)
    attempts_window = _count(db, BlockAttempt, BlockAttempt.completed_at >= window_start)
    attempts_passed = _count(db, BlockAttempt, BlockAttempt.passed.is_(True))
    given_up_total = _count(db, BlockAttempt, BlockAttempt.gave_up.is_(True))
    block_pass_rate = attempts_passed / attempts_total_blocks if attempts_total_blocks else 0.0

    final_total = _count(db, FinalRun, FinalRun.status == "completed")
    final_window = _count(
        db,
        FinalRun,
        FinalRun.status == "completed",
        FinalRun.completed_at >= window_start,
    )
    final_passed = _count(
        db,
        FinalRun,
        FinalRun.status == "completed",
        FinalRun.correct_ratio >= settings.pass_threshold,
    )
    avg_ratio_value = db.scalar(
        select(func.avg(FinalRun.correct_ratio)).where(FinalRun.status == "completed")
    )
    final_avg_ratio = float(avg_ratio_value) if avg_ratio_value is not None else 0.0

    business = {
        "students_total": users_total,
        "students_registered_window": users_window,
        "chapters_total": _count(db, Chapter),
        "chapters_published": _count(db, Chapter, Chapter.is_published.is_(True)),
        "block_attempts_total": attempts_total_blocks,
        "block_attempts_window": attempts_window,
        "block_attempts_passed": attempts_passed,
        "block_pass_rate": round(block_pass_rate, 4),
        "blocks_given_up_total": given_up_total,
        "final_tests_completed_total": final_total,
        "final_tests_completed_window": final_window,
        "final_average_ratio": round(final_avg_ratio, 4),
        "final_pass_rate": round(final_passed / final_total, 4) if final_total else 0.0,
    }

    registered = users_total
    started_blocks = _distinct_users(db, BlockAttempt.user_id)
    completed_finals = _distinct_users(
        db, FinalRun.user_id, FinalRun.status == "completed"
    )
    passed_finals = _distinct_users(
        db,
        FinalRun.user_id,
        FinalRun.status == "completed",
        FinalRun.correct_ratio >= settings.pass_threshold,
    )
    funnel_steps = [
        ("registered", "Зарегистрировались", registered),
        ("started_paragraph_tests", "Начали тесты по абзацам", started_blocks),
        ("completed_final_test", "Завершили выходной тест", completed_finals),
        ("passed_final_test", "Сдали выходной тест", passed_finals),
    ]
    funnel = [
        {
            "step": step,
            "title": title,
            "count": count,
            "conversion_from_start": round(count / registered, 4) if registered else 0.0,
        }
        for step, title, count in funnel_steps
    ]

    availability = {
        "sli": round(availability_sli, 6),
        "target": settings.slo_availability_target,
        "met": availability_met,
        "requests_total": total_requests,
        "errors_5xx": errors_5xx,
        "client_errors_4xx": client_errors,
    }
    latency = {
        "sli": round(latency_sli, 6),
        "target": settings.slo_latency_target,
        "slo_ms": settings.slo_latency_ms,
        "p99_upper_ms": p99_upper_ms,
        "met": latency_met,
        "buckets": {
            "le_100_ms": le_100,
            "le_300_ms": le_300,
            "le_1000_ms": le_1000,
            "gt_1000_ms": gt_1000,
        },
    }
    delivery = {
        "sli": round(delivery_success, 6),
        "target": settings.slo_delivery_success_target,
        "met": delivery_success_met and delivery_within_met,
        "success_met": delivery_success_met,
        "within_met": delivery_within_met,
        "attempts_total": attempts_total,
        "sent": len(sent_rows),
        "failed": failed_rows,
        "within_seconds": settings.slo_delivery_within_seconds,
        "within_rate": round(delivery_within_rate, 6),
    }
    outbox_slo = {
        "met": outbox_fresh,
        "max_age_seconds": settings.slo_outbox_max_age_seconds,
        "oldest_age_seconds": stats["oldest_age_seconds"],
        "backlog": stats["backlog"],
        "dlq": stats["dlq"],
    }
    overall_met = (
        availability_met
        and latency_met
        and delivery["met"]
        and outbox_fresh
        and not error_budget["exhausted"]
    )

    return {
        "generated_at": isoformat_utc(now),
        "window": {
            "days": settings.slo_window_days,
            "started_at": isoformat_utc(window_start),
            "ended_at": isoformat_utc(now),
        },
        "overall_met": overall_met,
        "slos": {
            "availability": availability,
            "latency": latency,
            "error_budget": error_budget,
            "delivery": delivery,
            "outbox_freshness": outbox_slo,
        },
        "business": business,
        "funnel": funnel,
        "cache": get_cache().stats(),
        "queue": stats,
    }


def render_metrics(db: Session | None = None) -> str:
    """Текст для /metrics в формате Prometheus: реестр процесса + gauge из БД."""

    text = registry.render_prometheus()
    gauges: list[tuple[str, dict[str, str], float]] = []
    cache_stats = get_cache().stats()
    gauges.append(
        (
            "adaptive_reading_cache_info",
            {
                "backend": str(cache_stats["backend"]),
                "degraded": "true" if cache_stats["degraded"] else "false",
            },
            1.0,
        )
    )
    if db is not None:
        try:
            stats = queue_stats(db)
        except Exception:  # noqa: BLE001 - /metrics не должен падать из-за БД
            stats = None
        if stats is not None:
            for state in ("pending", "processing", "delivered", "dlq"):
                gauges.append(
                    ("adaptive_reading_outbox_events", {"state": state}, float(stats[state]))
                )
            gauges.append(
                (
                    "adaptive_reading_outbox_oldest_age_seconds",
                    {},
                    float(stats["oldest_age_seconds"]),
                )
            )
    return text + render_gauge_lines(gauges)
