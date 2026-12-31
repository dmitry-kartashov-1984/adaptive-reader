"""Файл лога ответов: JSON Lines, по строке на каждый ответ пользователя."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import get_settings
from ..timeutils import utcnow

_log_lock = threading.Lock()


def get_log_path() -> Path:
    settings = get_settings()
    return Path(settings.answer_log_path)


def record_answers(records: list[dict[str, Any]]) -> None:
    """Дописывает пачку записей в файл лога одной операцией под блокировкой.

    Каждая запись содержит как минимум: user, question, answer, is_correct.
    Файл дополняется после фиксации транзакции БД; БД остаётся источником истины.
    """

    if not records:
        return
    path = get_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = utcnow().isoformat()
    lines: list[str] = []
    for record in records:
        payload = {
            "timestamp": record.get("timestamp", timestamp),
            "user": record["user"],
            "mode": record.get("mode", "paragraph"),
            "question_id": record.get("question_id"),
            "question": record["question"],
            "answer": record.get("answer", ""),
            "is_correct": bool(record["is_correct"]),
        }
        for extra_key in ("attempt_id", "final_run_id", "iteration", "timed_out"):
            if extra_key in record:
                payload[extra_key] = record[extra_key]
        lines.append(json.dumps(payload, ensure_ascii=False))
    with _log_lock:
        with path.open("a", encoding="utf-8") as log_file:
            log_file.write("\n".join(lines) + "\n")


def log_answer(
    *,
    user: str,
    mode: str,
    question_id: int,
    question: str,
    answer: str,
    is_correct: bool,
    **extra: Any,
) -> None:
    record: dict[str, Any] = {
        "timestamp": datetime.now().astimezone().isoformat(),
        "user": user,
        "mode": mode,
        "question_id": question_id,
        "question": question,
        "answer": answer,
        "is_correct": is_correct,
    }
    record.update(extra)
    record_answers([record])
