"""Аналитика по главе: раскраска итераций, корреляция, таблицы и графики."""

from __future__ import annotations

from fastapi import APIRouter

from ..dependencies import CurrentUser, DbSession
from ..services.analytics import build_analytics

router = APIRouter(prefix="/api", tags=["analytics"])


@router.get("/chapters/{chapter_id}/analytics")
def read_analytics(chapter_id: int, user: CurrentUser, db: DbSession) -> dict:
    return build_analytics(db, user, chapter_id)
