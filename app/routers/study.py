"""Поэтапное прохождение: прогресс, тест параграфа, попытки абзацев и сдача."""

from __future__ import annotations

from fastapi import APIRouter, status

from ..dependencies import CurrentUser, DbSession
from ..errors import DomainError
from ..schemas import (
    AttemptResultOut,
    BlockAttemptCreate,
    ChapterProgressOut,
    ParagraphTestOut,
)
from ..services.content import get_chapter_for_read
from ..services.testing import (
    build_paragraph_test,
    build_progress,
    give_up_block,
    submit_block_attempt,
)

router = APIRouter(prefix="/api", tags=["study"])


@router.get("/chapters/{chapter_id}/progress", response_model=ChapterProgressOut)
def read_progress(chapter_id: int, user: CurrentUser, db: DbSession) -> dict:
    chapter = get_chapter_for_read(db, chapter_id, include_unpublished=user.is_admin)
    return build_progress(db, user, chapter)


@router.get("/paragraphs/{paragraph_id}/test", response_model=ParagraphTestOut)
def read_paragraph_test(paragraph_id: int, user: CurrentUser, db: DbSession) -> dict:
    return build_paragraph_test(db, user, paragraph_id)


@router.post(
    "/blocks/{block_id}/attempts",
    response_model=AttemptResultOut,
    status_code=status.HTTP_201_CREATED,
)
def create_block_attempt(
    block_id: int,
    payload: BlockAttemptCreate,
    user: CurrentUser,
    db: DbSession,
) -> dict:
    return submit_block_attempt(db, user, block_id, payload.answers)


@router.post(
    "/blocks/{block_id}/give-up",
    response_model=AttemptResultOut,
    status_code=status.HTTP_201_CREATED,
)
def give_up_block_endpoint(block_id: int, user: CurrentUser, db: DbSession) -> dict:
    return give_up_block(db, user, block_id)


@router.get("/chapters/{chapter_id}/paragraphs/{position}", include_in_schema=False)
def resolve_paragraph_id(chapter_id: int, position: int, user: CurrentUser, db: DbSession) -> dict:
    """Вспомогательный поиск id параграфа по позиции для HTML-страницы теста."""

    chapter = get_chapter_for_read(db, chapter_id, include_unpublished=user.is_admin)
    paragraph = next((item for item in chapter.paragraphs if item.position == position), None)
    if paragraph is None:
        raise DomainError(404, "Параграф не найден")
    return {"paragraph_id": paragraph.id, "chapter_id": chapter.id, "position": paragraph.position}
