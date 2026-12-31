"""Тесты выходного теста: 12 вопросов, замены, таймер, истечение срока, повторы."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from conftest import (
    complete_chapter,
    parse_dt,
    read_log_lines,
    register_student,
    seed_chapter_id,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Chapter, FinalAnswer, FinalQuestion, FinalRun, Question
from app.timeutils import utcnow

FINAL_QUESTION_KEYS = {"question_id", "position", "text"}


def _load_base_questions(session_factory: sessionmaker[Session]) -> list[dict[str, Any]]:
    with session_factory() as session:
        questions = session.scalars(
            select(Question).where(Question.is_final_base.is_(True)).order_by(Question.id)
        ).all()
        result = []
        for question in questions:
            block = question.block
            paragraph = block.paragraph
            result.append(
                {
                    "id": question.id,
                    "text": question.text,
                    "semantic_group": question.semantic_group,
                    "block_id": block.id,
                    "paragraph_id": paragraph.id,
                    "paragraph_position": paragraph.position,
                    "block_position": block.position,
                }
            )
        return result


def _assert_question_shape(questions: list[dict[str, Any]]) -> None:
    assert len(questions) == 12
    assert [item["position"] for item in questions] == list(range(1, 13))
    assert len({item["question_id"] for item in questions}) == 12
    for item in questions:
        assert set(item) == FINAL_QUESTION_KEYS
    raw = json.dumps(questions, ensure_ascii=False)
    for forbidden in ("key_hash", "answer_key", "correct_answer", "semantic_group"):
        assert forbidden not in raw


def _answers_from_questions(
    questions: list[dict[str, Any]],
    answer_map: dict[str, str],
) -> list[dict[str, Any]]:
    return [
        {"question_id": question["question_id"], "answer": answer_map[question["text"]]}
        for question in questions
    ]


def test_final_start_requires_completed_chapter(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    client = make_client()
    headers, _ = register_student(client, "ИС-31", 1)

    response = client.post(f"/api/chapters/{chapter_id}/final/start", headers=headers)
    assert response.status_code == 409, response.text


def test_final_start_all_correct_returns_twelve_base_questions_and_resume(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    base_questions = _load_base_questions(session_factory)
    assert len(base_questions) == 12
    base_ids = {question["id"] for question in base_questions}

    client = make_client()
    headers, _ = register_student(client, "ИС-32", 2)
    complete_chapter(client, headers, chapter_id, answer_map)

    started = client.post(f"/api/chapters/{chapter_id}/final/start", headers=headers)
    assert started.status_code == 201, started.text
    start_payload = started.json()
    assert start_payload["run_no"] == 1
    assert start_payload["is_first"] is True
    assert start_payload["resumed"] is False
    assert start_payload["deadline_at"] is not None
    assert start_payload["remaining_seconds"] is not None
    assert 0 < start_payload["remaining_seconds"] <= 900

    started_at = parse_dt(start_payload["started_at"])
    deadline_at = parse_dt(start_payload["deadline_at"])
    assert deadline_at - started_at == timedelta(seconds=900)

    questions = start_payload["questions"]
    _assert_question_shape(questions)
    assert {item["question_id"] for item in questions} == base_ids

    resumed = client.post(f"/api/chapters/{chapter_id}/final/start", headers=headers)
    assert resumed.status_code == 200, resumed.text
    resumed_payload = resumed.json()
    assert resumed_payload["resumed"] is True
    assert resumed_payload["run_id"] == start_payload["run_id"]
    assert parse_dt(resumed_payload["deadline_at"]) == parse_dt(start_payload["deadline_at"])
    assert parse_dt(resumed_payload["started_at"]) == parse_dt(start_payload["started_at"])
    assert resumed_payload["is_first"] is True
    assert resumed_payload["run_no"] == 1
    _assert_question_shape(resumed_payload["questions"])
    assert resumed_payload["questions"] == questions

    with session_factory() as session:
        runs_count = session.scalar(select(func.count(FinalRun.id)))
        stored = session.get(FinalRun, start_payload["run_id"])
        assert runs_count == 1
        assert stored is not None
        assert parse_dt(stored.deadline_at.isoformat()) == deadline_at


def test_final_replaces_incorrectly_answered_base_question(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    base_questions = _load_base_questions(session_factory)
    base_ids = {question["id"] for question in base_questions}
    wrong_base = next(
        item
        for item in base_questions
        if item["paragraph_position"] == 1 and item["block_position"] == 1
    )

    client = make_client()
    headers, _ = register_student(client, "ИС-33", 3)
    complete_chapter(
        client,
        headers,
        chapter_id,
        answer_map,
        wrong_texts_by_block={wrong_base["block_id"]: {wrong_base["text"]}},
    )

    started = client.post(f"/api/chapters/{chapter_id}/final/start", headers=headers)
    assert started.status_code == 201, started.text
    payload = started.json()
    questions = payload["questions"]
    _assert_question_shape(questions)

    returned_ids = {item["question_id"] for item in questions}
    assert wrong_base["id"] not in returned_ids
    assert base_ids - {wrong_base["id"]} <= returned_ids
    replacements = returned_ids - base_ids
    assert len(replacements) == 1
    replacement_id = next(iter(replacements))

    with session_factory() as session:
        run = session.get(FinalRun, payload["run_id"])
        assert run is not None
        rows = session.scalars(
            select(FinalQuestion).where(FinalQuestion.final_run_id == run.id)
        ).all()
        assert len(rows) == 12
        by_base = {row.base_question_id: row for row in rows}
        replacement_row = by_base[wrong_base["id"]]
        assert replacement_row.question_id == replacement_id
        assert replacement_row.is_replacement is True
        assert replacement_row.question_id != wrong_base["id"]
        replacement_question = session.get(Question, replacement_row.question_id)
        assert replacement_question is not None
        assert replacement_question.is_final_base is False
        assert replacement_question.semantic_group == wrong_base["semantic_group"]
        assert replacement_question.block_id == wrong_base["block_id"]
        assert replacement_question.block.paragraph.id == wrong_base["paragraph_id"]
        for base in base_questions:
            if base["id"] == wrong_base["id"]:
                continue
            row = by_base[base["id"]]
            assert row.question_id == base["id"]
            assert row.is_replacement is False


def test_final_timer_expiry_new_run_and_conflicts(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
    settings_env: Path,
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    log_path = settings_env
    client = make_client()
    headers, user = register_student(client, "ИС-34", 4)
    complete_chapter(client, headers, chapter_id, answer_map)

    log_before = len(read_log_lines(log_path))
    assert log_before > 0

    started = client.post(f"/api/chapters/{chapter_id}/final/start", headers=headers)
    assert started.status_code == 201, started.text
    run1 = started.json()
    questions1 = run1["questions"]
    _assert_question_shape(questions1)

    with session_factory() as session:
        run = session.get(FinalRun, run1["run_id"])
        assert run is not None
        run.deadline_at = utcnow() - timedelta(minutes=5)
        session.commit()

    timed_out = client.post(
        f"/api/final-runs/{run1['run_id']}/submit",
        json={"answers": _answers_from_questions(questions1, answer_map)},
        headers=headers,
    )
    assert timed_out.status_code == 200, timed_out.text
    result = timed_out.json()
    assert result["timed_out"] is True
    assert result["correct_count"] == 0
    assert result["total_count"] == 12
    assert result["correct_ratio"] == 0.0
    assert result["status"] == "completed"
    assert result["run_no"] == 1
    assert result["completed_at"] is not None
    assert result["deadline_at"] is not None

    with session_factory() as session:
        stored = session.get(FinalRun, run1["run_id"])
        assert stored is not None
        assert stored.status == "completed"
        assert stored.timed_out is True
        assert stored.correct_count == 0
        answers = session.scalars(
            select(FinalAnswer).where(FinalAnswer.final_run_id == run1["run_id"])
        ).all()
        assert len(answers) == 12
        assert all(answer.is_correct is False for answer in answers)

    log_after_timeout = read_log_lines(log_path)
    assert len(log_after_timeout) == log_before + 12
    added = log_after_timeout[log_before:]
    assert all(line["mode"] == "final" for line in added)
    assert all(line["is_correct"] is False for line in added)
    assert all(line["user"] == user["login"] for line in added)
    assert all(line["timed_out"] is True for line in added)
    assert all("question" in line and "answer" in line for line in added)

    repeat_submit = client.post(
        f"/api/final-runs/{run1['run_id']}/submit",
        json={"answers": []},
        headers=headers,
    )
    assert repeat_submit.status_code == 409, repeat_submit.text

    second_start = client.post(f"/api/chapters/{chapter_id}/final/start", headers=headers)
    assert second_start.status_code == 201, second_start.text
    run2 = second_start.json()
    assert run2["run_id"] != run1["run_id"]
    assert run2["run_no"] == 2
    assert run2["is_first"] is False
    assert run2["resumed"] is False
    assert run2["deadline_at"] is None
    assert run2["remaining_seconds"] is None
    questions2 = run2["questions"]
    _assert_question_shape(questions2)

    second_result = client.post(
        f"/api/final-runs/{run2['run_id']}/submit",
        json={"answers": _answers_from_questions(questions2, answer_map)},
        headers=headers,
    )
    assert second_result.status_code == 200, second_result.text
    payload2 = second_result.json()
    assert payload2["timed_out"] is False
    assert payload2["correct_count"] == 12
    assert payload2["total_count"] == 12
    assert payload2["correct_ratio"] == 1.0
    assert payload2["run_no"] == 2
    assert payload2["status"] == "completed"

    duplicate_submit = client.post(
        f"/api/final-runs/{run2['run_id']}/submit",
        json={"answers": _answers_from_questions(questions2, answer_map)},
        headers=headers,
    )
    assert duplicate_submit.status_code == 409, duplicate_submit.text

    with session_factory() as session:
        chapter = session.get(Chapter, chapter_id)
        assert chapter is not None
        runs = session.scalars(
            select(FinalRun).where(FinalRun.user_id.is_not(None)).order_by(FinalRun.run_no)
        ).all()
        assert [run.run_no for run in runs] == [1, 2]
