"""Публичное чтение глав и пагинированный список."""

from __future__ import annotations

import math

from fastapi import APIRouter, Query, Response
from sqlalchemy import func, select

from ..config import get_settings
from ..dependencies import CurrentUser, DbSession
from ..models import Block, Chapter, Paragraph, Question
from ..schemas import ChapterListOut, ChapterReadingOut
from ..services.cache import (
    chapter_key,
    chapter_list_key,
    get_cache,
    get_content_version,
)
from ..services.content import build_reading_payload, get_chapter_for_read

router = APIRouter(prefix="/api", tags=["chapters"])


@router.get("/chapters", response_model=ChapterListOut)
def list_chapters(
    user: CurrentUser,
    db: DbSession,
    response: Response,
    page: int = Query(default=1, ge=1),
    size: int | None = Query(default=None, ge=1),
) -> dict:
    settings = get_settings()
    page_size = min(size or settings.pages_default_size, settings.pages_max_size)
    cache = get_cache()
    version = get_content_version(db)
    key = chapter_list_key(page, page_size, version, include_unpublished=user.is_admin)
    cached = cache.get_json(key)
    response.headers["X-Content-Version"] = str(version)
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return cached

    filters = [] if user.is_admin else [Chapter.is_published.is_(True)]

    total = db.scalar(select(func.count(Chapter.id)).where(*filters)) or 0
    pages = math.ceil(total / page_size) if total else 0

    paragraph_count = (
        select(func.count(Paragraph.id)).where(Paragraph.chapter_id == Chapter.id).scalar_subquery()
    )
    block_count = (
        select(func.count(Block.id))
        .join(Paragraph, Block.paragraph_id == Paragraph.id)
        .where(Paragraph.chapter_id == Chapter.id)
        .scalar_subquery()
    )
    question_count = (
        select(func.count(Question.id))
        .join(Block, Question.block_id == Block.id)
        .join(Paragraph, Block.paragraph_id == Paragraph.id)
        .where(Paragraph.chapter_id == Chapter.id)
        .scalar_subquery()
    )

    rows = db.execute(
        select(
            Chapter.id,
            Chapter.title,
            Chapter.description,
            Chapter.is_published,
            paragraph_count.label("paragraph_count"),
            block_count.label("block_count"),
            question_count.label("question_count"),
        )
        .where(*filters)
        .order_by(Chapter.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    payload = {
        "items": [
            {
                "id": row.id,
                "title": row.title,
                "description": row.description,
                "is_published": row.is_published,
                "paragraph_count": row.paragraph_count,
                "block_count": row.block_count,
                "question_count": row.question_count,
            }
            for row in rows
        ],
        "total": total,
        "page": page,
        "size": page_size,
        "pages": pages,
    }
    cache.set_json(key, payload)
    response.headers["X-Cache"] = "MISS"
    return payload


@router.get("/chapters/{chapter_id}", response_model=ChapterReadingOut)
def read_chapter(
    chapter_id: int, user: CurrentUser, db: DbSession, response: Response
) -> dict:
    cache = get_cache()
    version = get_content_version(db)
    key = chapter_key(chapter_id, version, include_unpublished=user.is_admin)
    cached = cache.get_json(key)
    response.headers["X-Content-Version"] = str(version)
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return cached
    chapter = get_chapter_for_read(db, chapter_id, include_unpublished=user.is_admin)
    payload = build_reading_payload(chapter)
    cache.set_json(key, payload)
    response.headers["X-Cache"] = "MISS"
    return payload
