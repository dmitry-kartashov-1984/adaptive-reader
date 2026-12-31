"""Аналитика: раскраска итераций, таблицы и коэффициент корреляции Пирсона."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import BlockAttempt, FinalRun, User
from ..timeutils import as_utc
from .colors import NEUTRAL_COLOR, ratio_to_color
from .content import get_chapter_for_read, validate_final_content
from .testing import is_paragraph_complete, load_chapter_attempts


def pearson(xs: list[float], ys: list[float]) -> float | None:
    """Коэффициент корреляции Пирсона; None при n < 2 или нулевой вариации."""

    n = len(xs)
    if n < 2 or len(ys) != n:
        return None
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    denominator_x = sum((x - mean_x) ** 2 for x in xs)
    denominator_y = sum((y - mean_y) ** 2 for y in ys)
    denominator = (denominator_x * denominator_y) ** 0.5
    if denominator < 1e-12:
        return None
    value = max(-1.0, min(1.0, numerator / denominator))
    return value


def _round_r(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _interpret_r(value: float | None) -> str:
    if value is None:
        return (
            "Недостаточно данных или нет вариации: нужны минимум два абзаца с разным "
            "числом попыток и разными итоговыми долями"
        )
    magnitude = abs(value)
    if magnitude < 0.3:
        strength = "слабая"
    elif magnitude < 0.7:
        strength = "умеренная"
    else:
        strength = "сильная"
    if abs(value) < 0.05:
        return "линейная связь не обнаружена"
    direction = "положительная" if value > 0 else "отрицательная"
    return f"{strength} {direction} связь"


def _block_status(attempts: list[BlockAttempt]) -> str:
    if not attempts:
        return "not_started"
    latest = attempts[-1]
    if latest.passed:
        return "passed"
    if latest.gave_up:
        return "gave_up"
    return "in_progress"


def build_analytics(db: Session, user: User, chapter_id: int) -> dict:
    chapter = get_chapter_for_read(db, chapter_id, include_unpublished=user.is_admin)
    attempts_by_block = load_chapter_attempts(db, user.id, chapter)
    paragraphs = sorted(chapter.paragraphs, key=lambda item: item.position)

    blocks_payload: list[dict] = []
    flat_raw: list[tuple] = []
    for paragraph in paragraphs:
        for block in sorted(paragraph.blocks, key=lambda item: item.position):
            attempts = sorted(
                attempts_by_block.get(block.id, []),
                key=lambda attempt: (attempt.iteration, attempt.id),
            )
            iterations: list[dict] = []
            for attempt in attempts:
                color = ratio_to_color(attempt.correct_ratio)
                iteration_payload = {
                    "iteration": attempt.iteration,
                    "correct_count": attempt.correct_count,
                    "total_count": attempt.total_count,
                    "correct_ratio": attempt.correct_ratio or 0.0,
                    "passed": attempt.passed,
                    "gave_up": attempt.gave_up,
                    "completed_at": attempt.completed_at,
                    "color": color,
                }
                iterations.append(iteration_payload)
                flat_raw.append((attempt, block, paragraph, iteration_payload))

            ratios = [attempt.correct_ratio or 0.0 for attempt in attempts]
            blocks_payload.append(
                {
                    "block_id": block.id,
                    "paragraph_id": paragraph.id,
                    "paragraph_position": paragraph.position,
                    "paragraph_title": paragraph.title,
                    "position": block.position,
                    "difficulty": block.difficulty,
                    "title": block.title,
                    "text": block.text,
                    "attempts_count": len(attempts),
                    "status": _block_status(attempts),
                    "first_ratio": ratios[0] if ratios else None,
                    "last_ratio": ratios[-1] if ratios else None,
                    "best_ratio": max(ratios) if ratios else None,
                    "last_color": iterations[-1]["color"] if iterations else dict(NEUTRAL_COLOR),
                    "iterations": iterations,
                }
            )

    flat_raw.sort(key=lambda item: (as_utc(item[0].completed_at), item[0].id))
    flat_payload: list[dict] = []
    for attempt_no, (attempt, block, paragraph, iteration_payload) in enumerate(flat_raw, start=1):
        flat_payload.append(
            {
                "attempt_no": attempt_no,
                "block_id": block.id,
                "paragraph_position": paragraph.position,
                "paragraph_title": paragraph.title,
                "block_position": block.position,
                "block_title": block.title,
                "iteration": attempt.iteration,
                "correct_count": attempt.correct_count,
                "total_count": attempt.total_count,
                "correct_ratio": attempt.correct_ratio or 0.0,
                "passed": attempt.passed,
                "gave_up": attempt.gave_up,
                "completed_at": attempt.completed_at,
                "color": iteration_payload["color"],
            }
        )

    flat_ratios = [item["correct_ratio"] for item in flat_payload]
    cumulative: list[dict] = []
    for length in range(2, len(flat_ratios) + 1):
        value = pearson(
            [float(index) for index in range(1, length + 1)],
            flat_ratios[:length],
        )
        cumulative.append({"attempts": length, "r": _round_r(value)})

    observations = [
        {
            "block_id": block["block_id"],
            "title": block["title"],
            "paragraph_position": block["paragraph_position"],
            "block_position": block["position"],
            "attempts": block["attempts_count"],
            "last_ratio": block["last_ratio"],
        }
        for block in blocks_payload
        if block["attempts_count"] > 0
    ]
    pearson_r = pearson(
        [float(item["attempts"]) for item in observations],
        [float(item["last_ratio"]) for item in observations],
    )

    final_runs = db.scalars(
        select(FinalRun)
        .where(FinalRun.user_id == user.id, FinalRun.chapter_id == chapter.id)
        .order_by(FinalRun.run_no)
    ).all()

    chapter_completed = bool(paragraphs) and all(
        is_paragraph_complete(paragraph, attempts_by_block) for paragraph in paragraphs
    )
    content_issue = validate_final_content(db, chapter)
    final_ready = chapter_completed and content_issue is None
    if not chapter_completed:
        blocked_reason = "Завершите оба параграфа: все абзацы должны быть пройдены или пропущены"
    else:
        blocked_reason = content_issue

    max_iterations = max((len(block["iterations"]) for block in blocks_payload), default=0)
    return {
        "chapter_id": chapter.id,
        "chapter_title": chapter.title,
        "threshold": get_settings().pass_threshold,
        "paragraphs": [
            {
                "paragraph_id": paragraph.id,
                "position": paragraph.position,
                "title": paragraph.title,
            }
            for paragraph in paragraphs
        ],
        "blocks": blocks_payload,
        "max_iterations": max_iterations,
        "iterations_flat": flat_payload,
        "summary": {
            "blocks_total": len(blocks_payload),
            "blocks_started": sum(1 for block in blocks_payload if block["attempts_count"] > 0),
            "blocks_passed": sum(1 for block in blocks_payload if block["status"] == "passed"),
            "blocks_gave_up": sum(1 for block in blocks_payload if block["status"] == "gave_up"),
            "blocks_not_started": sum(
                1 for block in blocks_payload if block["status"] == "not_started"
            ),
            "total_attempts": len(flat_payload),
            "chapter_completed": chapter_completed,
            "final_ready": final_ready,
            "final_blocked_reason": None if final_ready else blocked_reason,
        },
        "correlation": {
            "pearson_r": _round_r(pearson_r),
            "n_blocks": len(observations),
            "interpretation": _interpret_r(pearson_r),
            "points": observations,
            "cumulative": cumulative,
        },
        "final_runs": [
            {
                "run_id": run.id,
                "run_no": run.run_no,
                "is_first": run.is_first,
                "status": run.status,
                "timed_out": run.timed_out,
                "correct_count": run.correct_count,
                "total_count": run.total_count,
                "correct_ratio": run.correct_ratio,
                "started_at": run.started_at,
                "completed_at": run.completed_at,
            }
            for run in final_runs
        ],
    }
