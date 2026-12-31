"""Загрузка глав, представление структуры и проверка готовности к выходному тесту."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..errors import DomainError
from ..models import Block, Chapter, Paragraph, Question

FINAL_QUESTION_COUNT = 12


def chapter_loader_options():
    """Явная загрузка всей структуры главы без N+1."""

    return (
        selectinload(Chapter.paragraphs)
        .selectinload(Paragraph.blocks)
        .selectinload(Block.questions)
        .selectinload(Question.answer_key)
    )


def get_chapter_for_read(
    db: Session, chapter_id: int, *, include_unpublished: bool = False
) -> Chapter:
    stmt = select(Chapter).where(Chapter.id == chapter_id).options(chapter_loader_options())
    chapter = db.scalars(stmt).first()
    if chapter is None or (not chapter.is_published and not include_unpublished):
        raise DomainError(404, "Глава не найдена")
    return chapter


def build_reading_payload(chapter: Chapter) -> dict:
    return {
        "id": chapter.id,
        "title": chapter.title,
        "description": chapter.description,
        "is_published": chapter.is_published,
        "paragraphs": [
            {
                "id": paragraph.id,
                "position": paragraph.position,
                "title": paragraph.title,
                "blocks": [
                    {
                        "id": block.id,
                        "position": block.position,
                        "difficulty": block.difficulty,
                        "title": block.title,
                        "text": block.text,
                        "question_count": len(block.questions),
                    }
                    for block in sorted(paragraph.blocks, key=lambda item: item.position)
                ],
            }
            for paragraph in sorted(chapter.paragraphs, key=lambda item: item.position)
        ],
    }


def build_admin_structure(chapter: Chapter) -> dict:
    return {
        "id": chapter.id,
        "title": chapter.title,
        "description": chapter.description,
        "is_published": chapter.is_published,
        "paragraphs": [
            {
                "id": paragraph.id,
                "chapter_id": paragraph.chapter_id,
                "position": paragraph.position,
                "title": paragraph.title,
                "blocks": [
                    {
                        "id": block.id,
                        "paragraph_id": block.paragraph_id,
                        "position": block.position,
                        "difficulty": block.difficulty,
                        "title": block.title,
                        "text": block.text,
                        "questions": [
                            {
                                "id": question.id,
                                "block_id": question.block_id,
                                "position": question.position,
                                "text": question.text,
                                "semantic_group": question.semantic_group,
                                "is_final_base": question.is_final_base,
                                "has_key": question.answer_key is not None,
                            }
                            for question in sorted(block.questions, key=lambda item: item.position)
                        ],
                    }
                    for block in sorted(paragraph.blocks, key=lambda item: item.position)
                ],
            }
            for paragraph in sorted(chapter.paragraphs, key=lambda item: item.position)
        ],
    }


def validate_final_content(db: Session, chapter: Chapter) -> str | None:
    """Проверяет, что по главе можно детерминированно собрать ровно 12 вопросов.

    Возвращает текст причины или None, если контент готов.
    """

    paragraphs = sorted(chapter.paragraphs, key=lambda item: item.position)
    if [paragraph.position for paragraph in paragraphs] != [1, 2]:
        return "В главе должно быть ровно два параграфа с позициями 1 и 2"

    all_questions: list[Question] = []
    for paragraph in paragraphs:
        blocks = sorted(paragraph.blocks, key=lambda item: item.position)
        if not blocks:
            return f"В параграфе {paragraph.position} нет абзацев"
        previous_difficulty = 0
        for block in blocks:
            if block.difficulty <= previous_difficulty:
                return (
                    f"В параграфе {paragraph.position} сложность абзацев должна строго "
                    "возрастать"
                )
            previous_difficulty = block.difficulty
            questions = sorted(block.questions, key=lambda item: item.position)
            if not questions:
                return f"В абзаце «{block.title}» нет вопросов — нужен минимум один вопрос с ключом"
            for question in questions:
                if question.answer_key is None:
                    return f"У вопроса №{question.id} не настроен ключ ответа"
            all_questions.extend(questions)

    base_count = sum(1 for question in all_questions if question.is_final_base)
    spare_count = len(all_questions) - base_count
    if base_count != FINAL_QUESTION_COUNT:
        return (
            f"Базовых вопросов для выходного теста должно быть ровно {FINAL_QUESTION_COUNT} "
            f"(сейчас {base_count})"
        )
    if spare_count < FINAL_QUESTION_COUNT:
        return (
            f"Для замены неверно отвеченных базовых вопросов нужно не менее "
            f"{FINAL_QUESTION_COUNT} небазовых вопросов (сейчас {spare_count})"
        )
    return None
