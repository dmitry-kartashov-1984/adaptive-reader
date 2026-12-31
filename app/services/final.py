"""Выходной тест по главе: подбор 12 вопросов, таймер 15 минут, оценивание и лог."""

from __future__ import annotations

import math
import re
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import DomainError
from ..models import (
    AnswerKey,
    BlockAnswer,
    BlockAttempt,
    FinalAnswer,
    FinalQuestion,
    FinalRun,
    Question,
    User,
)
from ..security import normalize_answer, verify_secret
from ..timeutils import as_utc, utcnow
from .audit import record_answers
from .content import FINAL_QUESTION_COUNT, get_chapter_for_read, validate_final_content
from .metrics import registry
from .outbox import enqueue_final_test_completed
from .testing import is_paragraph_complete, load_chapter_attempts

_WORD_RE = re.compile(r"[0-9a-zа-я]+")
_STOPWORDS = frozenset(
    {
        "что",
        "как",
        "какой",
        "какая",
        "какое",
        "какие",
        "чем",
        "чего",
        "для",
        "при",
        "или",
        "его",
        "она",
        "они",
        "это",
        "этот",
        "эта",
        "эти",
        "называется",
        "называют",
        "верно",
        "ли",
        "не",
        "на",
        "по",
        "из",
        "в",
        "с",
        "к",
        "о",
        "об",
        "от",
        "до",
        "за",
        "же",
        "бы",
        "у",
        "и",
        "а",
        "но",
        "то",
        "все",
        "всех",
        "можно",
        "нужно",
        "имеет",
        "происходит",
    }
)


def _tokens(text: str) -> set[str]:
    normalized = text.casefold().replace("ё", "е")
    return {
        token
        for token in _WORD_RE.findall(normalized)
        if len(token) >= 3 and token not in _STOPWORDS
    }


def lexical_similarity(first: str, second: str) -> float:
    left, right = _tokens(first), _tokens(second)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _question_similarity(base: Question, candidate: Question) -> float:
    """Детерминированная близость: смысловая группа, абзац, лексика, позиция."""

    score = 3.0 if base.semantic_group == candidate.semantic_group else 0.0
    score += 1.0 if base.block_id == candidate.block_id else 0.0
    score += 2.0 * lexical_similarity(base.text, candidate.text)
    score += 0.2 * max(0.0, 1.0 - abs(base.position - candidate.position) / 10.0)
    return score


def _sort_key_question(question: Question) -> tuple[int, int, int]:
    return (
        question.block.paragraph.position,
        question.block.position,
        question.position,
    )


def _ever_correct_question_ids(db: Session, user_id: int) -> set[int]:
    rows = db.scalars(
        select(BlockAnswer.question_id)
        .join(BlockAttempt, BlockAnswer.block_attempt_id == BlockAttempt.id)
        .where(BlockAttempt.user_id == user_id, BlockAnswer.is_correct.is_(True))
        .distinct()
    ).all()
    return set(rows)


def select_final_questions(db: Session, user_id: int, chapter) -> list[dict]:
    """Собирает ровно 12 вопросов для выходного теста.

    Для каждого базового вопроса: если он хотя бы раз был отвечен верно в тестах
    параграфов — остаётся; иначе заменяется наиболее близким небазовым вопросом
    (та же semantic_group, тот же абзац, лексическое сходство, близость позиции).
    """

    all_questions: list[Question] = [
        question
        for paragraph in chapter.paragraphs
        for block in paragraph.blocks
        for question in block.questions
    ]
    all_questions.sort(key=_sort_key_question)
    base_questions = [question for question in all_questions if question.is_final_base]
    spare_questions = [question for question in all_questions if not question.is_final_base]

    if len(base_questions) != FINAL_QUESTION_COUNT:
        raise DomainError(
            409,
            f"Для выходного теста должно быть ровно {FINAL_QUESTION_COUNT} базовых вопросов",
        )
    if len(spare_questions) < FINAL_QUESTION_COUNT:
        raise DomainError(
            409,
            f"Для замены нужно не менее {FINAL_QUESTION_COUNT} небазовых вопросов",
        )

    ever_correct = _ever_correct_question_ids(db, user_id)
    selected: list[dict] = []
    used_spare_ids: set[int] = set()

    for position, base in enumerate(base_questions, start=1):
        if base.id in ever_correct:
            selected.append(
                {
                    "position": position,
                    "question": base,
                    "base_question_id": base.id,
                    "is_replacement": False,
                }
            )
            continue

        candidates = [q for q in spare_questions if q.id not in used_spare_ids]
        if not candidates:
            raise DomainError(409, "Недостаточно вопросов для замены неверно отвеченных")
        candidates.sort(
            key=lambda candidate: (
                -_question_similarity(base, candidate),
                _sort_key_question(candidate),
            )
        )
        chosen = candidates[0]
        used_spare_ids.add(chosen.id)
        selected.append(
            {
                "position": position,
                "question": chosen,
                "base_question_id": base.id,
                "is_replacement": True,
            }
        )
    return selected


def _questions_payload(db: Session, run_id: int) -> list[dict]:
    rows = db.execute(
        select(
            FinalQuestion.position.label("position"),
            Question.id.label("question_id"),
            Question.text.label("text"),
        )
        .join(Question, FinalQuestion.question_id == Question.id)
        .where(FinalQuestion.final_run_id == run_id)
        .order_by(FinalQuestion.position)
    ).all()
    return [
        {"question_id": row.question_id, "position": row.position, "text": row.text} for row in rows
    ]


def _remaining_seconds(run: FinalRun) -> int | None:
    if run.deadline_at is None:
        return None
    delta = (as_utc(run.deadline_at) - utcnow()).total_seconds()
    return max(0, math.ceil(delta))


def _get_run(db: Session, run_id: int) -> FinalRun | None:
    return db.scalars(select(FinalRun).where(FinalRun.id == run_id)).first()


def _get_active_run(db: Session, user_id: int, chapter_id: int) -> FinalRun | None:
    return db.scalars(
        select(FinalRun)
        .where(
            FinalRun.user_id == user_id,
            FinalRun.chapter_id == chapter_id,
            FinalRun.status == "in_progress",
        )
        .order_by(FinalRun.run_no.desc())
        .limit(1)
    ).first()


def _result_payload(run: FinalRun) -> dict:
    return {
        "run_id": run.id,
        "run_no": run.run_no,
        "status": run.status,
        "timed_out": run.timed_out,
        "correct_count": run.correct_count,
        "total_count": run.total_count,
        "correct_ratio": run.correct_ratio or 0.0,
        "started_at": as_utc(run.started_at),
        "completed_at": as_utc(run.completed_at) if run.completed_at else utcnow(),
        "deadline_at": as_utc(run.deadline_at) if run.deadline_at else None,
    }


def _start_payload(
    db: Session, run: FinalRun, *, resumed: bool, questions: list[dict] | None = None
) -> dict:
    if questions is None:
        questions = _questions_payload(db, run.id)
    return {
        "run_id": run.id,
        "run_no": run.run_no,
        "is_first": run.is_first,
        "resumed": resumed,
        "started_at": as_utc(run.started_at),
        "deadline_at": as_utc(run.deadline_at) if run.deadline_at else None,
        "remaining_seconds": _remaining_seconds(run),
        "questions": questions,
    }


def _finalize_run(
    db: Session, run: FinalRun, answers_map: dict[int, str], *, timed_out: bool
) -> dict:
    rows = db.execute(
        select(
            FinalQuestion.question_id.label("question_id"),
            Question.text.label("text"),
            AnswerKey.key_hash.label("key_hash"),
        )
        .join(Question, FinalQuestion.question_id == Question.id)
        .join(AnswerKey, AnswerKey.question_id == Question.id)
        .where(FinalQuestion.final_run_id == run.id)
        .order_by(FinalQuestion.position)
    ).all()
    if not rows:
        raise DomainError(409, "В выходном тесте нет вопросов")

    now = utcnow()
    graded: list[tuple[int, str, str, bool]] = []
    for row in rows:
        given = "" if timed_out else answers_map.get(row.question_id, "")
        is_correct = False if timed_out else verify_secret(normalize_answer(given), row.key_hash)
        graded.append((row.question_id, row.text, given, is_correct))

    correct_count = sum(1 for _, _, _, is_correct in graded if is_correct)
    total_count = len(graded)
    run.status = "completed"
    run.timed_out = timed_out
    run.completed_at = now
    run.correct_count = correct_count
    run.total_count = total_count
    run.correct_ratio = correct_count / total_count if total_count else 0.0

    user = db.get(User, run.user_id)
    user_login = user.login if user else f"user:{run.user_id}"
    try:
        for question_id, _, given, is_correct in graded:
            db.add(
                FinalAnswer(
                    final_run_id=run.id,
                    question_id=question_id,
                    given_answer=given,
                    is_correct=is_correct,
                    answered_at=now,
                )
            )
        # Событие outbox фиксируется в той же транзакции, что и результат теста.
        enqueue_final_test_completed(db, run, user_login=user_login)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DomainError(409, "Результат уже был сохранён, обновите страницу") from exc
    except Exception:
        db.rollback()
        raise

    registry.inc(
        "adaptive_reading_final_tests_completed_total",
        {"timed_out": "true" if timed_out else "false"},
    )
    record_answers(
        [
            {
                "user": user_login,
                "mode": "final",
                "question_id": question_id,
                "question": question_text,
                "answer": given,
                "is_correct": is_correct,
                "final_run_id": run.id,
                "timed_out": timed_out,
            }
            for question_id, question_text, given, is_correct in graded
        ]
    )
    return _result_payload(run)


def expire_if_needed(db: Session, run: FinalRun) -> bool:
    """Если время первого прохода истекло, завершает тест с нулевым результатом."""

    if (
        run.status == "in_progress"
        and run.deadline_at is not None
        and utcnow() > as_utc(run.deadline_at)
    ):
        _finalize_run(db, run, {}, timed_out=True)
        return True
    return False


def start_final_run(db: Session, user: User, chapter_id: int) -> dict:
    settings = get_settings()
    chapter = get_chapter_for_read(db, chapter_id, include_unpublished=user.is_admin)

    active = _get_active_run(db, user.id, chapter.id)
    if active is not None:
        if not expire_if_needed(db, active):
            return _start_payload(db, active, resumed=True)
        active = None

    attempts_by_block = load_chapter_attempts(db, user.id, chapter)
    paragraphs = sorted(chapter.paragraphs, key=lambda item: item.position)
    if len(paragraphs) != 2 or not all(
        is_paragraph_complete(paragraph, attempts_by_block) for paragraph in paragraphs
    ):
        raise DomainError(
            409,
            "Сначала завершите оба параграфа: все абзацы должны быть пройдены или пропущены",
        )
    issue = validate_final_content(db, chapter)
    if issue is not None:
        raise DomainError(409, issue)

    selected = select_final_questions(db, user.id, chapter)
    last_run_no = (
        db.scalar(
            select(func.max(FinalRun.run_no)).where(
                FinalRun.user_id == user.id, FinalRun.chapter_id == chapter.id
            )
        )
        or 0
    )
    run_no = last_run_no + 1
    is_first = run_no == 1
    now = utcnow()
    deadline = now + timedelta(seconds=settings.first_final_seconds) if is_first else None
    run = FinalRun(
        user_id=user.id,
        chapter_id=chapter.id,
        run_no=run_no,
        is_first=is_first,
        status="in_progress",
        started_at=now,
        deadline_at=deadline,
        timed_out=False,
        correct_count=0,
        total_count=len(selected),
        correct_ratio=None,
    )
    db.add(run)
    try:
        db.flush()
        for item in selected:
            db.add(
                FinalQuestion(
                    final_run_id=run.id,
                    question_id=item["question"].id,
                    base_question_id=item["base_question_id"],
                    position=item["position"],
                    is_replacement=item["is_replacement"],
                )
            )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        active = _get_active_run(db, user.id, chapter.id)
        if active is not None and not expire_if_needed(db, active):
            return _start_payload(db, active, resumed=True)
        raise DomainError(409, "Не удалось начать выходной тест, повторите попытку") from exc
    except Exception:
        db.rollback()
        raise

    questions = [
        {
            "question_id": item["question"].id,
            "position": item["position"],
            "text": item["question"].text,
        }
        for item in selected
    ]
    return _start_payload(db, run, resumed=False, questions=questions)


def get_final_run_state(db: Session, user: User, run_id: int) -> dict:
    run = _get_run(db, run_id)
    if run is None or run.user_id != user.id:
        raise DomainError(404, "Попытка выходного теста не найдена")

    if run.status == "in_progress":
        if expire_if_needed(db, run):
            return {
                "run_id": run.id,
                "run_no": run.run_no,
                "is_first": run.is_first,
                "status": run.status,
                "started_at": run.started_at,
                "deadline_at": run.deadline_at,
                "remaining_seconds": 0,
                "questions": None,
                "result": _result_payload(run),
            }
        return {
            "run_id": run.id,
            "run_no": run.run_no,
            "is_first": run.is_first,
            "status": run.status,
            "started_at": run.started_at,
            "deadline_at": run.deadline_at,
            "remaining_seconds": _remaining_seconds(run),
            "questions": _questions_payload(db, run.id),
            "result": None,
        }

    return {
        "run_id": run.id,
        "run_no": run.run_no,
        "is_first": run.is_first,
        "status": run.status,
        "started_at": run.started_at,
        "deadline_at": run.deadline_at,
        "remaining_seconds": 0,
        "questions": None,
        "result": _result_payload(run),
    }


def submit_final_run(db: Session, user: User, run_id: int, answers: list) -> dict:
    run = _get_run(db, run_id)
    if run is None or run.user_id != user.id:
        raise DomainError(404, "Попытка выходного теста не найдена")
    if run.status != "in_progress":
        raise DomainError(409, "Выходной тест уже завершён")

    if run.deadline_at is not None and utcnow() > as_utc(run.deadline_at):
        return _finalize_run(db, run, {}, timed_out=True)

    question_ids = set(
        db.scalars(
            select(FinalQuestion.question_id).where(FinalQuestion.final_run_id == run.id)
        ).all()
    )
    answer_map = {answer.question_id: answer.answer for answer in answers}
    if not set(answer_map).issubset(question_ids):
        raise DomainError(422, "В выходном тесте нет такого вопроса")
    return _finalize_run(db, run, answer_map, timed_out=False)
