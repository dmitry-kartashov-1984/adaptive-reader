"""API наблюдаемости для администратора: SLO, очередь и ручное управление DLQ."""

from __future__ import annotations

from fastapi import APIRouter, Query

from ..dependencies import AdminUser, DbSession
from ..services.observability import build_observability_report
from ..services.outbox import (
    list_events,
    process_queue,
    queue_stats,
    retry_dlq_event,
    serialize_event,
)

router = APIRouter(prefix="/api/admin", tags=["observability"])


@router.get("/observability")
def read_observability(_admin: AdminUser, db: DbSession) -> dict:
    return build_observability_report(db)


@router.get("/queue")
def read_queue(
    _admin: AdminUser,
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    return {
        "stats": queue_stats(db),
        "events": [serialize_event(event) for event in list_events(db, limit=limit)],
    }


@router.post("/queue/process")
def process_queue_now(
    _admin: AdminUser,
    db: DbSession,
    limit: int | None = Query(default=None, ge=1, le=200),
) -> dict:
    return {"summary": process_queue(db, limit=limit), "stats": queue_stats(db)}


@router.post("/queue/{event_id}/retry")
def retry_queue_event(event_id: int, _admin: AdminUser, db: DbSession) -> dict:
    event = retry_dlq_event(db, event_id)
    return {"event": serialize_event(event), "stats": queue_stats(db)}
