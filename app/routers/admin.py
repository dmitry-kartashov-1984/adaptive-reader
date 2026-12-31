"""Администрирование контента: главы, параграфы, абзацы, вопросы и ключи."""

from __future__ import annotations

from fastapi import APIRouter, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..config import get_settings
from ..dependencies import AdminUser, DbSession
from ..errors import DomainError
from ..models import (
    AnswerKey,
    Block,
    BlockAnswer,
    BlockAttempt,
    Chapter,
    FinalAnswer,
    FinalQuestion,
    FinalRun,
    Paragraph,
    Question,
)
from ..schemas import (
    BlockAdminOut,
    BlockCreate,
    BlockUpdate,
    ChapterCreate,
    ChapterStructureOut,
    ChapterUpdate,
    ParagraphAdminOut,
    ParagraphCreate,
    ParagraphUpdate,
    QuestionAdminOut,
    QuestionCreate,
    QuestionUpdate,
)
from ..security import hash_secret, normalize_answer
from ..services.cache import bump_content_version
from ..services.content import (
    FINAL_QUESTION_COUNT,
    build_admin_structure,
    get_chapter_for_read,
)

router = APIRouter(prefix="/api/admin", tags=["admin-content"])


def _chapter_or_404(db: DbSession, chapter_id: int) -> Chapter:
    return get_chapter_for_read(db, chapter_id, include_unpublished=True)


def _question_payload(question: Question) -> dict:
    return {
        "id": question.id,
        "block_id": question.block_id,
        "position": question.position,
        "text": question.text,
        "semantic_group": question.semantic_group,
        "is_final_base": question.is_final_base,
        "has_key": question.answer_key is not None,
    }


def _block_payload(block: Block) -> dict:
    return {
        "id": block.id,
        "paragraph_id": block.paragraph_id,
        "position": block.position,
        "difficulty": block.difficulty,
        "title": block.title,
        "text": block.text,
        "questions": [
            _question_payload(question)
            for question in sorted(block.questions, key=lambda item: item.position)
        ],
    }


def _paragraph_payload(paragraph: Paragraph) -> dict:
    return {
        "id": paragraph.id,
        "chapter_id": paragraph.chapter_id,
        "position": paragraph.position,
        "title": paragraph.title,
        "blocks": [
            _block_payload(block)
            for block in sorted(paragraph.blocks, key=lambda item: item.position)
        ],
    }


def _base_questions_count(db: DbSession, chapter_id: int, *, exclude_id: int | None = None) -> int:
    stmt = (
        select(func.count(Question.id))
        .join(Block, Question.block_id == Block.id)
        .join(Paragraph, Block.paragraph_id == Paragraph.id)
        .where(Paragraph.chapter_id == chapter_id, Question.is_final_base.is_(True))
    )
    if exclude_id is not None:
        stmt = stmt.where(Question.id != exclude_id)
    return db.scalar(stmt) or 0


def _commit_or_conflict(db: DbSession, detail: str) -> None:
    """Фиксирует изменение контента и в той же транзакции повышает версию кеша."""

    bump_content_version(db)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DomainError(409, detail) from exc


# ---------------------------------------------------------------------------
# Главы
# ---------------------------------------------------------------------------


@router.post("/chapters", response_model=ChapterStructureOut, status_code=status.HTTP_201_CREATED)
def create_chapter(payload: ChapterCreate, _admin: AdminUser, db: DbSession) -> dict:
    chapter = Chapter(
        title=payload.title,
        description=payload.description.strip(),
        is_published=payload.is_published,
    )
    db.add(chapter)
    _commit_or_conflict(db, "Глава с таким названием уже существует")
    db.refresh(chapter)
    return build_admin_structure(_chapter_or_404(db, chapter.id))


@router.get("/chapters/{chapter_id}/structure", response_model=ChapterStructureOut)
def read_chapter_structure(chapter_id: int, _admin: AdminUser, db: DbSession) -> dict:
    return build_admin_structure(_chapter_or_404(db, chapter_id))


@router.patch("/chapters/{chapter_id}", response_model=ChapterStructureOut)
def update_chapter(
    chapter_id: int, payload: ChapterUpdate, _admin: AdminUser, db: DbSession
) -> dict:
    chapter = _chapter_or_404(db, chapter_id)
    fields = payload.model_dump(exclude_unset=True)
    if "title" in fields:
        chapter.title = fields["title"]
    if "description" in fields:
        chapter.description = (fields["description"] or "").strip()
    if "is_published" in fields:
        chapter.is_published = fields["is_published"]
    _commit_or_conflict(db, "Глава с таким названием уже существует")
    return build_admin_structure(_chapter_or_404(db, chapter_id))


@router.delete(
    "/chapters/{chapter_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response
)
def delete_chapter(chapter_id: int, _admin: AdminUser, db: DbSession) -> Response:
    chapter = _chapter_or_404(db, chapter_id)
    final_runs = db.scalar(select(func.count(FinalRun.id)).where(FinalRun.chapter_id == chapter.id))
    block_ids = [block.id for paragraph in chapter.paragraphs for block in paragraph.blocks]
    attempts = 0
    if block_ids:
        attempts = (
            db.scalar(
                select(func.count(BlockAttempt.id)).where(BlockAttempt.block_id.in_(block_ids))
            )
            or 0
        )
    if final_runs or attempts:
        raise DomainError(409, "Нельзя удалить главу: по ней уже есть результаты тестирования")
    db.delete(chapter)
    _commit_or_conflict(db, "Не удалось удалить главу из-за связанных записей")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Параграфы
# ---------------------------------------------------------------------------


@router.post(
    "/chapters/{chapter_id}/paragraphs",
    response_model=ParagraphAdminOut,
    status_code=status.HTTP_201_CREATED,
)
def create_paragraph(
    chapter_id: int, payload: ParagraphCreate, _admin: AdminUser, db: DbSession
) -> dict:
    chapter = _chapter_or_404(db, chapter_id)
    existing_positions = {paragraph.position for paragraph in chapter.paragraphs}
    if len(existing_positions) >= 2:
        raise DomainError(409, "В главе уже два параграфа — больше добавить нельзя")
    position = payload.position
    if position is None:
        position = next((value for value in (1, 2) if value not in existing_positions), None)
    if position is None or position in existing_positions:
        raise DomainError(409, "Позиция параграфа должна быть 1 или 2 и быть свободной")
    paragraph = Paragraph(chapter_id=chapter.id, position=position, title=payload.title)
    db.add(paragraph)
    _commit_or_conflict(db, "Параграф с такой позицией уже существует")
    db.refresh(paragraph)
    return _paragraph_payload(paragraph)


@router.patch("/paragraphs/{paragraph_id}", response_model=ParagraphAdminOut)
def update_paragraph(
    paragraph_id: int, payload: ParagraphUpdate, _admin: AdminUser, db: DbSession
) -> dict:
    paragraph = db.get(Paragraph, paragraph_id)
    if paragraph is None:
        raise DomainError(404, "Параграф не найден")
    paragraph.title = payload.title
    _commit_or_conflict(db, "Не удалось сохранить параграф")
    return _paragraph_payload(paragraph)


@router.delete(
    "/paragraphs/{paragraph_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_paragraph(paragraph_id: int, _admin: AdminUser, db: DbSession) -> Response:
    paragraph = db.get(Paragraph, paragraph_id)
    if paragraph is None:
        raise DomainError(404, "Параграф не найден")
    attempts = db.scalar(
        select(func.count(BlockAttempt.id))
        .join(Block, BlockAttempt.block_id == Block.id)
        .where(Block.paragraph_id == paragraph.id)
    )
    if attempts:
        raise DomainError(409, "Нельзя удалить параграф: по его абзацам уже есть попытки")
    db.delete(paragraph)
    _commit_or_conflict(db, "Не удалось удалить параграф из-за связанных записей")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Абзацы
# ---------------------------------------------------------------------------


@router.post(
    "/paragraphs/{paragraph_id}/blocks",
    response_model=BlockAdminOut,
    status_code=status.HTTP_201_CREATED,
)
def create_block(paragraph_id: int, payload: BlockCreate, _admin: AdminUser, db: DbSession) -> dict:
    paragraph = db.get(Paragraph, paragraph_id)
    if paragraph is None:
        raise DomainError(404, "Параграф не найден")
    blocks = sorted(paragraph.blocks, key=lambda item: item.position)
    previous_difficulty = blocks[-1].difficulty if blocks else 0
    difficulty = payload.difficulty if payload.difficulty is not None else previous_difficulty + 1
    if difficulty <= previous_difficulty:
        raise DomainError(
            422,
            "Сложность абзаца должна быть выше сложности предыдущего абзаца в параграфе",
        )
    position = blocks[-1].position + 1 if blocks else 1
    block = Block(
        paragraph_id=paragraph.id,
        position=position,
        difficulty=difficulty,
        title=payload.title,
        text=payload.text,
    )
    db.add(block)
    _commit_or_conflict(db, "Не удалось добавить абзац")
    db.refresh(block)
    return _block_payload(block)


@router.patch("/blocks/{block_id}", response_model=BlockAdminOut)
def update_block(block_id: int, payload: BlockUpdate, _admin: AdminUser, db: DbSession) -> dict:
    block = db.get(Block, block_id)
    if block is None:
        raise DomainError(404, "Абзац не найден")
    fields = payload.model_dump(exclude_unset=True)
    if "title" in fields:
        block.title = fields["title"]
    if "text" in fields:
        block.text = fields["text"]
    _commit_or_conflict(db, "Не удалось сохранить абзац")
    return _block_payload(block)


@router.delete(
    "/blocks/{block_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response
)
def delete_block(block_id: int, _admin: AdminUser, db: DbSession) -> Response:
    block = db.get(Block, block_id)
    if block is None:
        raise DomainError(404, "Абзац не найден")
    attempts = db.scalar(
        select(func.count(BlockAttempt.id)).where(BlockAttempt.block_id == block.id)
    )
    if attempts:
        raise DomainError(409, "Нельзя удалить абзац: по нему уже есть попытки")
    db.delete(block)
    _commit_or_conflict(db, "Не удалось удалить абзац из-за связанных записей")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Вопросы и ключи
# ---------------------------------------------------------------------------


@router.get("/blocks/{block_id}/questions", response_model=list[QuestionAdminOut])
def list_block_questions(block_id: int, _admin: AdminUser, db: DbSession) -> list[dict]:
    block = db.get(Block, block_id)
    if block is None:
        raise DomainError(404, "Абзац не найден")
    return [
        _question_payload(question)
        for question in sorted(block.questions, key=lambda q: q.position)
    ]


@router.post(
    "/blocks/{block_id}/questions",
    response_model=QuestionAdminOut,
    status_code=status.HTTP_201_CREATED,
)
def create_question(
    block_id: int, payload: QuestionCreate, _admin: AdminUser, db: DbSession
) -> dict:
    block = db.get(Block, block_id)
    if block is None:
        raise DomainError(404, "Абзац не найден")
    chapter_id = block.paragraph.chapter_id
    if payload.is_final_base and _base_questions_count(db, chapter_id) >= FINAL_QUESTION_COUNT:
        raise DomainError(
            409,
            f"В главе уже {FINAL_QUESTION_COUNT} базовых вопросов для выходного теста",
        )
    settings = get_settings()
    position = max((question.position for question in block.questions), default=0) + 1
    question = Question(
        block_id=block.id,
        position=position,
        text=payload.text,
        semantic_group=payload.semantic_group,
        is_final_base=payload.is_final_base,
    )
    question.answer_key = AnswerKey(
        key_hash=hash_secret(normalize_answer(payload.answer_key), settings.hash_iterations)
    )
    db.add(question)
    _commit_or_conflict(db, "Не удалось добавить вопрос")
    db.refresh(question)
    return _question_payload(question)


@router.patch("/questions/{question_id}", response_model=QuestionAdminOut)
def update_question(
    question_id: int, payload: QuestionUpdate, _admin: AdminUser, db: DbSession
) -> dict:
    question = db.get(Question, question_id)
    if question is None:
        raise DomainError(404, "Вопрос не найден")
    fields = payload.model_dump(exclude_unset=True)
    if fields.get("is_final_base") is True and not question.is_final_base:
        chapter_id = question.block.paragraph.chapter_id
        if _base_questions_count(db, chapter_id, exclude_id=question.id) >= FINAL_QUESTION_COUNT:
            raise DomainError(
                409,
                f"В главе уже {FINAL_QUESTION_COUNT} базовых вопросов для выходного теста",
            )
    if "text" in fields:
        question.text = fields["text"]
    if "semantic_group" in fields:
        question.semantic_group = fields["semantic_group"]
    if "is_final_base" in fields:
        question.is_final_base = fields["is_final_base"]
    if "answer_key" in fields and fields["answer_key"] is not None:
        settings = get_settings()
        new_hash = hash_secret(normalize_answer(fields["answer_key"]), settings.hash_iterations)
        if question.answer_key is None:
            question.answer_key = AnswerKey(key_hash=new_hash)
        else:
            question.answer_key.key_hash = new_hash
    _commit_or_conflict(db, "Не удалось сохранить вопрос")
    db.refresh(question)
    return _question_payload(question)


def _question_reference_count(db: DbSession, question_id: int) -> int:
    total = 0
    for model in (BlockAnswer, FinalAnswer, FinalQuestion):
        total += (
            db.scalar(select(func.count(model.id)).where(model.question_id == question_id)) or 0
        )
    return total


@router.delete(
    "/questions/{question_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_question(question_id: int, _admin: AdminUser, db: DbSession) -> Response:
    question = db.get(Question, question_id)
    if question is None:
        raise DomainError(404, "Вопрос не найден")
    if _question_reference_count(db, question.id):
        raise DomainError(
            409,
            "Нельзя удалить вопрос: по нему уже есть ответы или он включён в выходной тест",
        )
    db.delete(question)
    _commit_or_conflict(db, "Не удалось удалить вопрос из-за связанных записей")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
