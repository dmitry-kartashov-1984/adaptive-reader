"""Поэтапное прохождение: попытки по абзацам, повторы, сдача и прогресс главы."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..errors import DomainError
from ..models import Block, BlockAnswer, BlockAttempt, Chapter, FinalRun, Paragraph, User
from ..security import normalize_answer, verify_secret
from ..timeutils import utcnow
from .audit import record_answers
from .colors import ratio_to_color
from .content import validate_final_content
from .metrics import registry

TERMINAL_STATUSES = ("passed", "gave_up")


def _terminal(attempt: BlockAttempt | None) -> bool:
    return attempt is not None and (bool(attempt.passed) or bool(attempt.gave_up))


def load_chapter_attempts(
    db: Session, user_id: int, chapter: Chapter
) -> dict[int, list[BlockAttempt]]:
    """Одним запросом загружает все попытки пользователя по абзацам главы."""

    block_ids = [block.id for paragraph in chapter.paragraphs for block in paragraph.blocks]
    result: dict[int, list[BlockAttempt]] = defaultdict(list)
    if not block_ids:
        return result
    attempts = db.scalars(
        select(BlockAttempt)
        .where(BlockAttempt.user_id == user_id, BlockAttempt.block_id.in_(block_ids))
        .order_by(BlockAttempt.iteration, BlockAttempt.id)
    ).all()
    for attempt in attempts:
        result[attempt.block_id].append(attempt)
    return result


def is_paragraph_complete(
    paragraph: Paragraph, attempts_by_block: dict[int, list[BlockAttempt]]
) -> bool:
    blocks = list(paragraph.blocks)
    if not blocks:
        return False
    return all(_terminal((attempts_by_block.get(block.id) or [None])[-1]) for block in blocks)


def _previous_paragraphs_complete(
    paragraph: Paragraph, attempts_by_block: dict[int, list[BlockAttempt]]
) -> bool:
    chapter = paragraph.chapter
    for other in sorted(chapter.paragraphs, key=lambda item: item.position):
        if other.position < paragraph.position and not is_paragraph_complete(
            other, attempts_by_block
        ):
            return False
    return True


def _chapter_for_paragraph(paragraph: Paragraph) -> Chapter:
    return paragraph.chapter


def _get_block_with_context(db: Session, block_id: int) -> Block | None:
    return db.scalars(select(Block).where(Block.id == block_id)).first()


def _chapters_accessible(chapter: Chapter, user: User) -> bool:
    return chapter.is_published or user.is_admin


def ensure_previous_complete(
    paragraph: Paragraph, attempts_by_block: dict[int, list[BlockAttempt]]
) -> None:
    if not _previous_paragraphs_complete(paragraph, attempts_by_block):
        raise DomainError(409, "Сначала завершите предыдущий параграф")


def _next_paragraph_id(paragraph: Paragraph) -> int | None:
    chapter = paragraph.chapter
    following = sorted(
        (other for other in chapter.paragraphs if other.position > paragraph.position),
        key=lambda item: item.position,
    )
    return following[0].id if following else None


def build_progress(db: Session, user: User, chapter: Chapter) -> dict:
    settings = get_settings()
    attempts_by_block = load_chapter_attempts(db, user.id, chapter)
    paragraphs_payload: list[dict] = []
    previous_complete = True

    for paragraph in sorted(chapter.paragraphs, key=lambda item: item.position):
        blocks_payload: list[dict] = []
        for block in sorted(paragraph.blocks, key=lambda item: item.position):
            attempts = attempts_by_block.get(block.id, [])
            latest = attempts[-1] if attempts else None
            if latest is None:
                status = "not_started"
            elif latest.passed:
                status = "passed"
            elif latest.gave_up:
                status = "gave_up"
            else:
                status = "in_progress"
            blocks_payload.append(
                {
                    "block_id": block.id,
                    "position": block.position,
                    "difficulty": block.difficulty,
                    "title": block.title,
                    "attempts_count": len(attempts),
                    "status": status,
                    "last_ratio": latest.correct_ratio if latest else None,
                    "iterations": [
                        {
                            "iteration": attempt.iteration,
                            "correct_count": attempt.correct_count,
                            "total_count": attempt.total_count,
                            "correct_ratio": attempt.correct_ratio or 0.0,
                            "passed": attempt.passed,
                            "gave_up": attempt.gave_up,
                            "completed_at": attempt.completed_at,
                            "color": ratio_to_color(attempt.correct_ratio),
                        }
                        for attempt in attempts
                    ],
                }
            )
        completed = is_paragraph_complete(paragraph, attempts_by_block)
        paragraphs_payload.append(
            {
                "paragraph_id": paragraph.id,
                "position": paragraph.position,
                "title": paragraph.title,
                "unlocked": previous_complete,
                "completed": completed,
                "blocks": blocks_payload,
            }
        )
        previous_complete = previous_complete and completed

    chapter_completed = bool(paragraphs_payload) and all(
        item["completed"] for item in paragraphs_payload
    )
    content_issue = validate_final_content(db, chapter)
    final_ready = chapter_completed and content_issue is None
    if not chapter_completed:
        blocked_reason = "Завершите оба параграфа: все абзацы должны быть пройдены или пропущены"
    else:
        blocked_reason = content_issue

    final_runs = db.scalars(
        select(FinalRun)
        .where(FinalRun.user_id == user.id, FinalRun.chapter_id == chapter.id)
        .order_by(FinalRun.run_no)
    ).all()
    active_final = next((run for run in final_runs if run.status == "in_progress"), None)

    return {
        "chapter_id": chapter.id,
        "paragraphs": paragraphs_payload,
        "chapter_completed": chapter_completed,
        "final_ready": final_ready,
        "final_blocked_reason": None if final_ready else blocked_reason,
        "final_runs": [
            {
                "run_id": run.id,
                "run_no": run.run_no,
                "is_first": run.is_first,
                "status": run.status,
                "started_at": run.started_at,
                "completed_at": run.completed_at,
                "deadline_at": run.deadline_at,
                "timed_out": run.timed_out,
                "correct_count": run.correct_count,
                "total_count": run.total_count,
                "correct_ratio": run.correct_ratio,
            }
            for run in final_runs
        ],
        "active_final_run_id": active_final.id if active_final else None,
        "threshold": settings.pass_threshold,
    }


def build_paragraph_test(db: Session, user: User, paragraph_id: int) -> dict:
    stmt = (
        select(Paragraph)
        .where(Paragraph.id == paragraph_id)
        .options(
            selectinload(Paragraph.chapter)
            .selectinload(Chapter.paragraphs)
            .selectinload(Paragraph.blocks)
            .selectinload(Block.questions),
            selectinload(Paragraph.blocks).selectinload(Block.questions),
        )
    )
    paragraph = db.scalars(stmt).first()
    if paragraph is None:
        raise DomainError(404, "Параграф не найден")
    chapter = _chapter_for_paragraph(paragraph)
    if not _chapters_accessible(chapter, user):
        raise DomainError(404, "Параграф не найден")

    attempts_by_block = load_chapter_attempts(db, user.id, chapter)
    ensure_previous_complete(paragraph, attempts_by_block)

    blocks = sorted(paragraph.blocks, key=lambda item: item.position)
    if not blocks:
        raise DomainError(409, "В параграфе нет абзацев")

    pending_blocks: list[dict] = []
    for block in blocks:
        attempts = attempts_by_block.get(block.id, [])
        latest = attempts[-1] if attempts else None
        if _terminal(latest):
            continue
        questions = sorted(block.questions, key=lambda item: item.position)
        if not questions:
            raise DomainError(409, f"В абзаце «{block.title}» нет вопросов")
        if any(question.answer_key is None for question in questions):
            raise DomainError(409, f"В абзаце «{block.title}» не настроены ключи ответов")
        pending_blocks.append(
            {
                "id": block.id,
                "position": block.position,
                "difficulty": block.difficulty,
                "title": block.title,
                "text": block.text,
                "iteration": (latest.iteration if latest else 0) + 1,
                "questions": [
                    {"id": question.id, "position": question.position, "text": question.text}
                    for question in questions
                ],
            }
        )

    return {
        "paragraph_id": paragraph.id,
        "paragraph_position": paragraph.position,
        "paragraph_title": paragraph.title,
        "chapter_id": chapter.id,
        "completed": not pending_blocks,
        "blocks": pending_blocks,
    }


def _result_payload(
    *,
    block: Block,
    attempt: BlockAttempt,
    paragraph: Paragraph,
    attempts_by_block: dict[int, list[BlockAttempt]],
    threshold: float,
) -> dict:
    paragraph_completed = is_paragraph_complete(paragraph, attempts_by_block)
    return {
        "block_id": block.id,
        "iteration": attempt.iteration,
        "correct_count": attempt.correct_count,
        "total_count": attempt.total_count,
        "correct_ratio": attempt.correct_ratio or 0.0,
        "threshold": threshold,
        "passed": attempt.passed,
        "gave_up": attempt.gave_up,
        "repeated_required": (not attempt.passed) and (not attempt.gave_up),
        "paragraph_completed": paragraph_completed,
        "next_paragraph_id": _next_paragraph_id(paragraph) if paragraph_completed else None,
    }


def submit_block_attempt(db: Session, user: User, block_id: int, answers: list) -> dict:
    settings = get_settings()
    block = _get_block_with_context(db, block_id)
    if block is None:
        raise DomainError(404, "Абзац не найден")
    paragraph = block.paragraph
    chapter = paragraph.chapter
    if not _chapters_accessible(chapter, user):
        raise DomainError(404, "Абзац не найден")

    attempts_by_block = load_chapter_attempts(db, user.id, chapter)
    ensure_previous_complete(paragraph, attempts_by_block)

    attempts = attempts_by_block.get(block.id, [])
    latest = attempts[-1] if attempts else None
    if _terminal(latest):
        raise DomainError(409, "Абзац уже завершён: пройден или пропущен")

    questions = sorted(block.questions, key=lambda item: item.position)
    if not questions:
        raise DomainError(409, "В абзаце нет вопросов")
    if any(question.answer_key is None for question in questions):
        raise DomainError(409, "Для вопроса не настроен ключ ответа")

    answer_map = {answer.question_id: answer.answer for answer in answers}
    expected_ids = {question.id for question in questions}
    if set(answer_map) != expected_ids:
        raise DomainError(
            422,
            "Нужно ответить на все вопросы абзаца и не добавлять вопросы из других абзацев",
        )

    now = utcnow()
    graded: list[tuple] = []
    for question in questions:
        given = answer_map[question.id]
        is_correct = verify_secret(normalize_answer(given), question.answer_key.key_hash)
        graded.append((question, given, is_correct))

    correct_count = sum(1 for _, _, is_correct in graded if is_correct)
    total_count = len(questions)
    correct_ratio = correct_count / total_count
    passed = correct_ratio >= settings.pass_threshold
    iteration = (latest.iteration if latest else 0) + 1

    attempt = BlockAttempt(
        user_id=user.id,
        block_id=block.id,
        iteration=iteration,
        started_at=now,
        completed_at=now,
        correct_count=correct_count,
        total_count=total_count,
        correct_ratio=correct_ratio,
        passed=passed,
        gave_up=False,
    )
    db.add(attempt)
    try:
        db.flush()
        for question, given, is_correct in graded:
            db.add(
                BlockAnswer(
                    block_attempt_id=attempt.id,
                    question_id=question.id,
                    given_answer=given,
                    is_correct=is_correct,
                    answered_at=now,
                )
            )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DomainError(409, "Попытка уже была сохранена, обновите страницу") from exc
    except Exception:
        db.rollback()
        raise

    registry.inc(
        "adaptive_reading_paragraph_attempts_total",
        {"result": "passed" if passed else "failed"},
    )
    record_answers(
        [
            {
                "user": user.login,
                "mode": "paragraph",
                "question_id": question.id,
                "question": question.text,
                "answer": given,
                "is_correct": is_correct,
                "attempt_id": attempt.id,
                "iteration": iteration,
            }
            for question, given, is_correct in graded
        ]
    )

    attempts_by_block[block.id] = [*attempts, attempt]
    return _result_payload(
        block=block,
        attempt=attempt,
        paragraph=paragraph,
        attempts_by_block=attempts_by_block,
        threshold=settings.pass_threshold,
    )


def give_up_block(db: Session, user: User, block_id: int) -> dict:
    settings = get_settings()
    block = _get_block_with_context(db, block_id)
    if block is None:
        raise DomainError(404, "Абзац не найден")
    paragraph = block.paragraph
    chapter = paragraph.chapter
    if not _chapters_accessible(chapter, user):
        raise DomainError(404, "Абзац не найден")

    attempts_by_block = load_chapter_attempts(db, user.id, chapter)
    ensure_previous_complete(paragraph, attempts_by_block)

    attempts = attempts_by_block.get(block.id, [])
    latest = attempts[-1] if attempts else None
    if _terminal(latest):
        raise DomainError(409, "Абзац уже завершён: пройден или пропущен")

    questions = sorted(block.questions, key=lambda item: item.position)
    if not questions:
        raise DomainError(409, "В абзаце нет вопросов")

    now = utcnow()
    iteration = (latest.iteration if latest else 0) + 1
    attempt = BlockAttempt(
        user_id=user.id,
        block_id=block.id,
        iteration=iteration,
        started_at=now,
        completed_at=now,
        correct_count=0,
        total_count=len(questions),
        correct_ratio=0.0,
        passed=False,
        gave_up=True,
    )
    db.add(attempt)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DomainError(409, "Попытка уже была сохранена, обновите страницу") from exc
    except Exception:
        db.rollback()
        raise

    registry.inc("adaptive_reading_blocks_given_up_total")
    attempts_by_block[block.id] = [*attempts, attempt]
    return _result_payload(
        block=block,
        attempt=attempt,
        paragraph=paragraph,
        attempts_by_block=attempts_by_block,
        threshold=settings.pass_threshold,
    )
