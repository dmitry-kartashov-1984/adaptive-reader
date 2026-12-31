"""Тесты занятия 12: кеш, очередь уведомлений, DLQ, SLO, метрики и дашборд."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import (
    admin_headers,
    complete_chapter,
    read_log_lines,
    register_student,
    seed_chapter_id,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.errors import DomainError
from app.models import (
    FinalAnswer,
    FinalRun,
    NotificationDelivery,
    OutboxEvent,
    SliMinuteBucket,
    User,
)
from app.services.cache import MemoryTTLCache, get_cache, reset_cache
from app.services.observability import build_observability_report
from app.services.outbox import (
    claim_batch,
    enqueue_event,
    process_queue,
    queue_stats,
    recover_expired_leases,
    retry_dlq_event,
)
from app.timeutils import as_utc, utcnow

TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "")
requires_redis = pytest.mark.skipif(not TEST_REDIS_URL, reason="TEST_REDIS_URL не задан")


def _notifications_path(settings_env: Path) -> Path:
    return settings_env.parent / "notifications.jsonl"


def _enqueue_test_event(
    session_factory: sessionmaker[Session], *, max_attempts: int | None = None
) -> int:
    with session_factory() as session:
        user = User(login="queue-student", group_no="Q-1", list_no=1, password_hash="x")
        session.add(user)
        session.flush()
        event = enqueue_event(
            session,
            event_type="final_test_completed",
            idempotency_key="final_test_completed:run:999",
            payload={"user_login": user.login, "run_id": 999},
            aggregate_type="final_run",
            aggregate_id=999,
            max_attempts=max_attempts,
        )
        session.commit()
        return event.id


# ---------------------------------------------------------------------------
# Кеш глав
# ---------------------------------------------------------------------------


def test_chapter_cache_hit_miss_and_invalidation(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    client = make_client()
    headers, _ = register_student(client, "ИС-41", 1)

    first = client.get(f"/api/chapters/{chapter_id}", headers=headers)
    assert first.status_code == 200, first.text
    assert first.headers["X-Cache"] == "MISS"
    assert first.headers["X-Content-Version"] == "1"

    second = client.get(f"/api/chapters/{chapter_id}", headers=headers)
    assert second.status_code == 200, second.text
    assert second.headers["X-Cache"] == "HIT"
    assert second.json() == first.json()

    list_first = client.get("/api/chapters", headers=headers)
    assert list_first.status_code == 200, list_first.text
    assert list_first.headers["X-Cache"] == "MISS"
    list_second = client.get("/api/chapters", headers=headers)
    assert list_second.headers["X-Cache"] == "HIT"
    assert list_second.json() == list_first.json()

    admin = admin_headers(client)
    updated = client.patch(
        f"/api/admin/chapters/{chapter_id}",
        json={"description": "Обновлённое описание после правки"},
        headers=admin,
    )
    assert updated.status_code == 200, updated.text

    after = client.get(f"/api/chapters/{chapter_id}", headers=headers)
    assert after.status_code == 200, after.text
    assert after.headers["X-Cache"] == "MISS"
    assert after.headers["X-Content-Version"] == "2"
    assert after.json()["description"] == "Обновлённое описание после правки"

    cached_again = client.get(f"/api/chapters/{chapter_id}", headers=headers)
    assert cached_again.headers["X-Cache"] == "HIT"

    stats = get_cache().stats()
    expected_backend = "redis" if TEST_REDIS_URL else "memory"
    assert stats["backend"] == expected_backend
    assert stats["hits"] >= 2
    assert stats["misses"] >= 2


def test_broken_redis_url_falls_back_to_memory(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6399/0")
    monkeypatch.setenv("CACHE_BACKEND", "auto")
    monkeypatch.setenv("FORCE_REDIS", "false")
    get_settings.cache_clear()
    reset_cache()

    client = make_client()
    headers, _ = register_student(client, "ИС-42", 1)
    first = client.get(f"/api/chapters/{chapter_id}", headers=headers)
    second = client.get(f"/api/chapters/{chapter_id}", headers=headers)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.headers["X-Cache"] == "MISS"
    assert second.headers["X-Cache"] == "HIT"

    facade = get_cache()
    stats = facade.stats()
    assert stats["backend"] == "redis"
    assert stats["active_backend"] == "memory"
    assert stats["degraded"] is True
    assert stats["errors"] >= 1


def test_memory_cache_ttl_expiry_and_eviction(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import cache as cache_module

    clock = {"now": 1000.0}
    monkeypatch.setattr(cache_module.time, "monotonic", lambda: clock["now"])
    store = MemoryTTLCache(max_items=2)
    store.set("a", "1", 5)
    store.set("b", "2", 5)
    assert store.get("a") == "1"
    store.set("c", "3", 5)
    assert store.get("a") is None
    assert store.get("b") == "2"
    assert store.get("c") == "3"
    clock["now"] += 6
    assert store.get("b") is None
    assert store.get("c") is None


@requires_redis
def test_redis_backend_cache_hit_miss(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
) -> None:
    import redis

    redis_client = redis.Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    settings = get_settings()
    prefix = f"{settings.cache_key_prefix}:*"
    try:
        existing = list(redis_client.scan_iter(match=prefix))
        if existing:
            redis_client.delete(*existing)

        chapter_id = seed_chapter_id(session_factory)
        client = make_client()
        headers, _ = register_student(client, "ИС-43", 1)
        first = client.get(f"/api/chapters/{chapter_id}", headers=headers)
        second = client.get(f"/api/chapters/{chapter_id}", headers=headers)
        assert first.status_code == 200, first.text
        assert second.status_code == 200, second.text
        assert first.headers["X-Cache"] == "MISS"
        assert second.headers["X-Cache"] == "HIT"

        facade = get_cache()
        assert facade.backend == "redis"
        assert facade.active_backend == "redis"
        assert facade.degraded is False
        assert list(redis_client.scan_iter(match=prefix))
    finally:
        remaining = list(redis_client.scan_iter(match=prefix))
        if remaining:
            redis_client.delete(*remaining)
        redis_client.close()


# ---------------------------------------------------------------------------
# Outbox: финализация, повторы, DLQ, аренда, идемпотентность
# ---------------------------------------------------------------------------


def test_finalization_creates_outbox_event_and_delivers(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
    settings_env: Path,
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    client = make_client()
    headers, user = register_student(client, "ИС-51", 1)
    complete_chapter(client, headers, chapter_id, answer_map)

    started = client.post(f"/api/chapters/{chapter_id}/final/start", headers=headers)
    assert started.status_code == 201, started.text
    start_payload = started.json()
    run_id = start_payload["run_id"]
    answers = [
        {"question_id": question["question_id"], "answer": answer_map[question["text"]]}
        for question in start_payload["questions"]
    ]
    submitted = client.post(
        f"/api/final-runs/{run_id}/submit", json={"answers": answers}, headers=headers
    )
    assert submitted.status_code == 200, submitted.text

    with session_factory() as session:
        events = session.scalars(select(OutboxEvent)).all()
        assert len(events) == 1
        event = events[0]
        assert event.event_type == "final_test_completed"
        assert event.state == "pending"
        assert event.idempotency_key == f"final_test_completed:run:{run_id}"
        assert event.aggregate_type == "final_run"
        assert event.aggregate_id == run_id
        assert event.payload["run_id"] == run_id
        assert event.payload["user_login"] == user["login"]
        assert event.payload["correct_count"] == 12

    admin = admin_headers(client)
    processed = client.post("/api/admin/queue/process", headers=admin)
    assert processed.status_code == 200, processed.text
    summary = processed.json()["summary"]
    assert summary["claimed"] == 1
    assert summary["delivered"] == 1
    assert summary["failed"] == 0

    queue_response = client.get("/api/admin/queue", headers=admin)
    assert queue_response.status_code == 200, queue_response.text
    queue_payload = queue_response.json()
    assert queue_payload["stats"]["delivered"] == 1
    assert queue_payload["stats"]["backlog"] == 0
    assert queue_payload["events"][0]["deliveries"][0]["status"] == "sent"

    lines = read_log_lines(_notifications_path(settings_env))
    assert len(lines) == 1
    assert lines[0]["event_type"] == "final_test_completed"
    assert lines[0]["recipient"] == user["login"]
    assert lines[0]["idempotency_key"] == f"final_test_completed:run:{run_id}"

    report_response = client.get("/api/admin/observability", headers=admin)
    assert report_response.status_code == 200, report_response.text
    report = report_response.json()
    assert report["slos"]["availability"]["met"] is True
    assert report["slos"]["availability"]["requests_total"] >= 1
    assert report["slos"]["delivery"]["sent"] == 1
    assert report["slos"]["delivery"]["met"] is True
    assert report["slos"]["outbox_freshness"]["met"] is True
    assert report["business"]["final_tests_completed_total"] == 1
    assert report["business"]["final_pass_rate"] == 1.0
    funnel = {item["step"]: item for item in report["funnel"]}
    assert funnel["registered"]["count"] == 1
    assert funnel["completed_final_test"]["count"] == 1
    assert funnel["passed_final_test"]["count"] == 1
    expected_backend = "redis" if TEST_REDIS_URL else "memory"
    assert report["cache"]["backend"] == expected_backend

    chapter_read = client.get(f"/api/chapters/{chapter_id}", headers=headers)
    assert chapter_read.status_code == 200, chapter_read.text

    metrics_response = client.get("/metrics")
    assert metrics_response.status_code == 200
    metrics_text = metrics_response.text
    assert 'adaptive_reading_final_tests_completed_total{timed_out="false"} 1' in metrics_text
    assert 'adaptive_reading_paragraph_attempts_total{result="passed"}' in metrics_text
    assert "adaptive_reading_users_registered_total 1" in metrics_text
    assert 'adaptive_reading_notifications_total{result="sent"} 1' in metrics_text
    assert 'adaptive_reading_outbox_events{state="delivered"} 1' in metrics_text
    assert 'adaptive_reading_cache_requests_total{result="miss"}' in metrics_text

    with session_factory() as session:
        buckets = session.scalars(select(SliMinuteBucket)).all()
        assert buckets
        assert sum(int(item.requests_total or 0) for item in buckets) >= 1


def test_finalization_rollback_leaves_no_event(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    client = make_client()
    headers, _ = register_student(client, "ИС-52", 1)
    complete_chapter(client, headers, chapter_id, answer_map)

    started = client.post(f"/api/chapters/{chapter_id}/final/start", headers=headers)
    assert started.status_code == 201, started.text
    start_payload = started.json()
    run_id = start_payload["run_id"]
    answers = [
        {"question_id": question["question_id"], "answer": answer_map[question["text"]]}
        for question in start_payload["questions"]
    ]

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("сбой записи события outbox")

    monkeypatch.setattr("app.services.final.enqueue_final_test_completed", boom)
    with pytest.raises(RuntimeError):
        client.post(
            f"/api/final-runs/{run_id}/submit", json={"answers": answers}, headers=headers
        )

    with session_factory() as session:
        run = session.get(FinalRun, run_id)
        assert run is not None
        assert run.status == "in_progress"
        assert run.completed_at is None
        assert session.scalar(select(func.count(FinalAnswer.id))) == 0
        assert session.scalar(select(func.count(OutboxEvent.id))) == 0


def test_outbox_retries_backoff_dlq_and_manual_retry(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    settings_env: Path,
) -> None:
    from app.services import outbox

    monkeypatch.setenv("OUTBOX_MAX_ATTEMPTS", "3")
    monkeypatch.setenv("OUTBOX_RETRY_BASE_SECONDS", "5")
    monkeypatch.setenv("OUTBOX_RETRY_MAX_SECONDS", "600")
    get_settings.cache_clear()
    event_id = _enqueue_test_event(session_factory)

    real_deliver = outbox.deliver_event

    def broken_deliver(event: OutboxEvent, *, now: object = None) -> dict:
        raise RuntimeError("канал недоступен")

    monkeypatch.setattr(outbox, "deliver_event", broken_deliver)
    t0 = utcnow()
    with session_factory() as session:
        first = process_queue(session, now=t0)
        assert first["claimed"] == 1
        assert first["failed"] == 1
        assert first["dead_lettered"] == 0
        event = session.get(OutboxEvent, event_id)
        assert event is not None
        assert event.state == "pending"
        assert event.attempts == 1
        delay = (as_utc(event.next_attempt_at) - t0).total_seconds()
        assert abs(delay - 5.0) < 0.01

        not_due = process_queue(session, now=t0 + timedelta(seconds=1))
        assert not_due["claimed"] == 0

        second = process_queue(session, now=t0 + timedelta(seconds=6))
        assert second["claimed"] == 1
        assert second["failed"] == 1
        event = session.get(OutboxEvent, event_id)
        assert event is not None
        assert event.attempts == 2
        assert event.state == "pending"
        delay = (as_utc(event.next_attempt_at) - (t0 + timedelta(seconds=6))).total_seconds()
        assert abs(delay - 10.0) < 0.01

        third = process_queue(session, now=t0 + timedelta(seconds=17))
        assert third["claimed"] == 1
        assert third["failed"] == 1
        assert third["dead_lettered"] == 1
        event = session.get(OutboxEvent, event_id)
        assert event is not None
        assert event.state == "dlq"
        assert event.attempts == 3
        assert event.last_error is not None
        assert "канал недоступен" in event.last_error

        deliveries = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.outbox_event_id == event_id
            )
        ).all()
        assert len(deliveries) == 3
        assert {item.status for item in deliveries} == {"failed"}

        stats = queue_stats(session, now=t0 + timedelta(seconds=18))
        assert stats["dlq"] == 1
        assert stats["backlog"] == 0
        nothing = process_queue(session, now=t0 + timedelta(seconds=18))
        assert nothing["claimed"] == 0

        monkeypatch.setattr(outbox, "deliver_event", real_deliver)
        retried = retry_dlq_event(session, event_id)
        assert retried.state == "pending"
        assert retried.attempts == 0

        success = process_queue(session)
        assert success["claimed"] == 1
        assert success["delivered"] == 1
        assert success["failed"] == 0
        event = session.get(OutboxEvent, event_id)
        assert event is not None
        assert event.state == "delivered"
        assert event.delivered_at is not None
        sent = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.outbox_event_id == event_id,
                NotificationDelivery.status == "sent",
            )
        ).all()
        assert len(sent) == 1
        assert sent[0].attempt == 1

        with pytest.raises(DomainError) as excinfo:
            retry_dlq_event(session, event_id)
        assert excinfo.value.status_code == 409
        with pytest.raises(DomainError) as missing:
            retry_dlq_event(session, 999_999)
        assert missing.value.status_code == 404

    lines = read_log_lines(_notifications_path(settings_env))
    assert len(lines) == 1


def test_outbox_expired_lease_recovery_and_dlq(
    session_factory: sessionmaker[Session],
) -> None:
    event_id = _enqueue_test_event(session_factory, max_attempts=2)
    t0 = utcnow()
    with session_factory() as session:
        claimed = claim_batch(session, 10, now=t0)
        assert [item.id for item in claimed] == [event_id]
        assert claimed[0].state == "processing"
        assert claimed[0].attempts == 1
        assert claimed[0].lease_expires_at is not None

        assert claim_batch(session, 10, now=t0 + timedelta(seconds=30)) == []

        recovered = recover_expired_leases(session, now=t0 + timedelta(seconds=61))
        assert recovered == 1
        event = session.get(OutboxEvent, event_id)
        assert event is not None
        assert event.state == "pending"
        assert event.attempts == 1
        assert event.lease_expires_at is None

        claimed_again = claim_batch(session, 10, now=t0 + timedelta(seconds=62))
        assert [item.id for item in claimed_again] == [event_id]
        assert claimed_again[0].attempts == 2
        assert claimed_again[0].state == "processing"

        recovered_again = recover_expired_leases(session, now=t0 + timedelta(seconds=200))
        assert recovered_again == 1
        event = session.get(OutboxEvent, event_id)
        assert event is not None
        assert event.state == "dlq"
        assert event.attempts == 2
        assert "Аренда" in (event.last_error or "")


def test_outbox_idempotency_skips_duplicate_delivery(
    session_factory: sessionmaker[Session],
    settings_env: Path,
) -> None:
    event_id = _enqueue_test_event(session_factory)
    with session_factory() as session:
        first = process_queue(session)
        assert first["delivered"] == 1
        event = session.get(OutboxEvent, event_id)
        assert event is not None
        assert event.state == "delivered"

        event.state = "pending"
        event.attempts = 0
        event.delivered_at = None
        event.lease_expires_at = None
        event.next_attempt_at = utcnow()
        session.commit()

        second = process_queue(session)
        assert second["claimed"] == 1
        assert second["duplicate"] == 1
        assert second["delivered"] == 1
        event = session.get(OutboxEvent, event_id)
        assert event is not None
        assert event.state == "delivered"

        sent_count = session.scalar(
            select(func.count(NotificationDelivery.id)).where(
                NotificationDelivery.outbox_event_id == event_id,
                NotificationDelivery.status == "sent",
            )
        )
        assert sent_count == 1

        now = utcnow()
        session.add(
            NotificationDelivery(
                outbox_event_id=event_id,
                attempt=2,
                channel="console",
                recipient="queue-student",
                status="sent",
                message_id="duplicate",
                created_at=now,
                delivered_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    lines = read_log_lines(_notifications_path(settings_env))
    assert len(lines) == 1


def test_worker_cli_processes_queue(
    session_factory: sessionmaker[Session],
    settings_env: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from app.worker import main as worker_main

    event_id = _enqueue_test_event(session_factory)
    exit_code = worker_main(["--once", "--no-prune"])
    assert exit_code == 0
    output = capsys.readouterr().out.strip().splitlines()
    payload = json.loads(output[-1])
    assert payload["delivered"] == 1
    assert payload["failed"] == 0
    assert payload["queue"]["delivered"] == 1
    assert "pruned_buckets" not in payload

    lines = read_log_lines(_notifications_path(settings_env))
    assert len(lines) == 1
    assert lines[0]["event_id"] == event_id


# ---------------------------------------------------------------------------
# SLO, бюджет ошибок, бизнес-метрики, доступ и /metrics
# ---------------------------------------------------------------------------


def test_observability_report_slo_and_error_budget(
    session_factory: sessionmaker[Session],
) -> None:
    now = utcnow()
    minute = now.replace(second=0, microsecond=0)
    with session_factory() as session:
        session.add_all(
            [
                SliMinuteBucket(
                    bucket_start=minute - timedelta(minutes=5),
                    requests_total=1000,
                    errors_5xx=2,
                    client_errors_4xx=10,
                    latency_le_100_ms=500,
                    latency_le_300_ms=900,
                    latency_le_1000_ms=999,
                    latency_gt_1000_ms=1,
                ),
                SliMinuteBucket(
                    bucket_start=minute - timedelta(minutes=4),
                    requests_total=1000,
                    errors_5xx=0,
                    client_errors_4xx=0,
                    latency_le_100_ms=900,
                    latency_le_300_ms=1000,
                    latency_le_1000_ms=1000,
                    latency_gt_1000_ms=0,
                ),
            ]
        )
        session.commit()
        report = build_observability_report(session, now=now)

    availability = report["slos"]["availability"]
    assert availability["requests_total"] == 2000
    assert availability["errors_5xx"] == 2
    assert availability["client_errors_4xx"] == 10
    assert availability["sli"] == pytest.approx(0.999)
    assert availability["met"] is True

    latency = report["slos"]["latency"]
    assert latency["sli"] == pytest.approx(0.95)
    assert latency["met"] is False
    assert latency["p99_upper_ms"] == 1000
    assert latency["buckets"]["le_300_ms"] == 1900
    assert latency["buckets"]["gt_1000_ms"] == 1

    budget = report["slos"]["error_budget"]
    assert budget["budget_minutes_total"] == pytest.approx(40.32)
    assert budget["bad_minutes"] == 1
    assert budget["remaining_minutes"] == pytest.approx(39.32)
    assert budget["exhausted"] is False
    assert budget["allowed_failures"] == pytest.approx(2.0)
    assert budget["failures_used"] == 2

    assert report["slos"]["delivery"]["sli"] == 1.0
    assert report["slos"]["delivery"]["met"] is True
    assert report["slos"]["outbox_freshness"]["met"] is True
    assert report["overall_met"] is False
    assert report["business"]["students_total"] == 0
    assert report["funnel"][0]["conversion_from_start"] == 0.0


def test_error_budget_exhausted(session_factory: sessionmaker[Session]) -> None:
    now = utcnow()
    minute = now.replace(second=0, microsecond=0)
    with session_factory() as session:
        for index in range(41):
            session.add(
                SliMinuteBucket(
                    bucket_start=minute - timedelta(minutes=index + 1),
                    requests_total=1,
                    errors_5xx=1,
                    client_errors_4xx=0,
                    latency_le_100_ms=1,
                    latency_le_300_ms=1,
                    latency_le_1000_ms=1,
                    latency_gt_1000_ms=0,
                )
            )
        session.commit()
        report = build_observability_report(session, now=now)

    budget = report["slos"]["error_budget"]
    assert budget["bad_minutes"] == 41
    assert budget["budget_minutes_total"] == pytest.approx(40.32)
    assert budget["remaining_minutes"] == 0.0
    assert budget["exhausted"] is True
    assert report["slos"]["availability"]["met"] is False
    assert report["overall_met"] is False


def test_observability_page_and_api_access(
    make_client: Callable[[], TestClient],
) -> None:
    client = make_client()
    student_headers, _ = register_student(client, "ИС-61", 1)
    assert client.get("/api/admin/observability", headers=student_headers).status_code == 403
    assert client.get("/api/admin/queue", headers=student_headers).status_code == 403
    assert (
        client.post("/api/admin/queue/process", headers=student_headers).status_code == 403
    )
    student_page = client.get("/observability")
    assert student_page.status_code in (200, 403)
    assert "только администратору" in student_page.text

    admin = admin_headers(client)
    report = client.get("/api/admin/observability", headers=admin)
    assert report.status_code == 200, report.text
    payload = report.json()
    for key in ("generated_at", "window", "overall_met", "slos", "business", "funnel"):
        assert key in payload
    for slo_key in (
        "availability",
        "latency",
        "error_budget",
        "delivery",
        "outbox_freshness",
    ):
        assert slo_key in payload["slos"]

    queue = client.get("/api/admin/queue", headers=admin)
    assert queue.status_code == 200, queue.text
    assert queue.json()["stats"]["backlog"] == 0
    assert queue.json()["events"] == []

    processed = client.post("/api/admin/queue/process", headers=admin)
    assert processed.status_code == 200, processed.text
    summary = processed.json()["summary"]
    assert summary["claimed"] == 0
    assert summary["delivered"] == 0

    page = client.get("/observability")
    assert page.status_code == 200
    assert "Наблюдаемость" in page.text
    assert "/static/js/observability.js" in page.text


def test_metrics_endpoint_and_http_metrics(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
) -> None:
    client = make_client()
    health = client.get("/api/health")
    assert health.status_code == 200

    first_metrics = client.get("/metrics")
    second_metrics = client.get("/metrics")
    assert first_metrics.status_code == 200
    assert first_metrics.headers["content-type"].startswith("text/plain")
    text = first_metrics.text
    for expected in (
        "# TYPE http_requests_total counter",
        'http_requests_total{method="GET",path="/api/health",status="200"} 1',
        'http_request_duration_seconds_bucket{method="GET",path="/api/health",le="0.3"}',
        'http_request_duration_seconds_count{method="GET",path="/api/health"} 1',
        "adaptive_reading_cache_info",
        'adaptive_reading_outbox_events{state="pending"} 0',
        "adaptive_reading_outbox_oldest_age_seconds",
    ):
        assert expected in text
    assert second_metrics.status_code == 200

    with session_factory() as session:
        buckets = session.scalars(select(SliMinuteBucket)).all()
        assert buckets
        assert sum(int(item.requests_total or 0) for item in buckets) == 1
