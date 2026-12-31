"""Тесты поэтапного прохождения: блокировка параграфов, порог, повторы, сдача, лог."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from conftest import (
    first_block_test,
    read_log_lines,
    register_student,
    seed_chapter_id,
    submit_block,
)
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

ATTEMPT_KEYS = {
    "block_id",
    "iteration",
    "correct_count",
    "total_count",
    "correct_ratio",
    "threshold",
    "passed",
    "gave_up",
    "repeated_required",
    "paragraph_completed",
    "next_paragraph_id",
}


def _find_key_like_keys(value: Any, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            lower = str(key).lower()
            if "key" in lower or "hash" in lower or "correct_answer" in lower:
                found.append(f"{path}.{key}")
            found.extend(_find_key_like_keys(item, f"{path}.{key}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(_find_key_like_keys(item, f"{path}[{index}]"))
    return found


def _paragraphs(progress_payload: dict) -> tuple[dict, dict]:
    paragraphs = sorted(progress_payload["paragraphs"], key=lambda item: item["position"])
    first, second = paragraphs[0], paragraphs[1]
    assert first["position"] == 1
    assert second["position"] == 2
    return first, second


def test_paragraph_locking_threshold_and_iterations(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    client = make_client()
    headers, user = register_student(client, "ИС-21", 5)

    progress = client.get(f"/api/chapters/{chapter_id}/progress", headers=headers)
    assert progress.status_code == 200, progress.text
    paragraph1, paragraph2 = _paragraphs(progress.json())
    assert paragraph1["unlocked"] is True
    assert paragraph2["unlocked"] is False
    assert paragraph1["completed"] is False and paragraph2["completed"] is False

    locked_test = client.get(f"/api/paragraphs/{paragraph2['paragraph_id']}/test", headers=headers)
    assert locked_test.status_code == 409, locked_test.text

    locked_block_id = paragraph2["blocks"][0]["block_id"]
    locked_attempt = client.post(
        f"/api/blocks/{locked_block_id}/attempts",
        json={"answers": [{"question_id": 1, "answer": "x"}]},
        headers=headers,
    )
    assert locked_attempt.status_code == 409, locked_attempt.text

    locked_give_up = client.post(f"/api/blocks/{locked_block_id}/give-up", headers=headers)
    assert locked_give_up.status_code == 409, locked_give_up.text

    first_test = client.get(f"/api/paragraphs/{paragraph1['paragraph_id']}/test", headers=headers)
    assert first_test.status_code == 200, first_test.text
    test_payload = first_test.json()
    assert test_payload["completed"] is False
    assert len(test_payload["blocks"]) == 3
    block1 = test_payload["blocks"][0]
    assert block1["iteration"] == 1
    assert block1["difficulty"] == 1

    # Ниже порога: все ответы неверны.
    wrong_response = submit_block(
        client,
        headers,
        block1,
        answer_map,
        wrong_texts={question["text"] for question in block1["questions"]},
    )
    assert wrong_response.status_code == 201, wrong_response.text
    wrong_payload = wrong_response.json()
    assert set(wrong_payload) == ATTEMPT_KEYS
    assert wrong_payload["passed"] is False
    assert wrong_payload["repeated_required"] is True
    assert wrong_payload["gave_up"] is False
    assert wrong_payload["correct_count"] == 0
    assert wrong_payload["total_count"] == len(block1["questions"])
    assert wrong_payload["correct_ratio"] == 0.0
    assert wrong_payload["threshold"] == 0.7
    assert wrong_payload["iteration"] == 1
    assert wrong_payload["paragraph_completed"] is False
    assert wrong_payload["next_paragraph_id"] is None

    raw = json.dumps(wrong_payload, ensure_ascii=False)
    assert "определённость" not in raw
    assert "key_hash" not in raw
    assert "answer_key" not in raw
    assert _find_key_like_keys(wrong_payload) == []

    # Абзац возвращается с iteration + 1.
    repeat_test = client.get(f"/api/paragraphs/{paragraph1['paragraph_id']}/test", headers=headers)
    assert repeat_test.status_code == 200
    assert repeat_test.json()["completed"] is False
    blocks_after_wrong = {block["id"]: block for block in repeat_test.json()["blocks"]}
    assert set(blocks_after_wrong) == {block["id"] for block in test_payload["blocks"]}
    assert blocks_after_wrong[block1["id"]]["iteration"] == 2
    assert blocks_after_wrong[block1["id"]]["questions"] == block1["questions"]

    # Проходим порог: 6 из 6.
    passed_response = submit_block(client, headers, blocks_after_wrong[block1["id"]], answer_map)
    assert passed_response.status_code == 201, passed_response.text
    passed_payload = passed_response.json()
    assert passed_payload["passed"] is True
    assert passed_payload["repeated_required"] is False
    assert passed_payload["iteration"] == 2
    assert passed_payload["correct_count"] == 6
    assert passed_payload["correct_ratio"] == 1.0

    # Пройденный абзац исчезает из pending.
    after_pass = client.get(f"/api/paragraphs/{paragraph1['paragraph_id']}/test", headers=headers)
    assert after_pass.status_code == 200
    pending_ids = [block["id"] for block in after_pass.json()["blocks"]]
    assert block1["id"] not in pending_ids
    assert len(pending_ids) == 2

    # Сдача завершает абзац и не требует повтора.
    remaining = after_pass.json()["blocks"]
    gave_up_response = client.post(f"/api/blocks/{remaining[0]['id']}/give-up", headers=headers)
    assert gave_up_response.status_code == 201, gave_up_response.text
    gave_up_payload = gave_up_response.json()
    assert gave_up_payload["gave_up"] is True
    assert gave_up_payload["passed"] is False
    assert gave_up_payload["repeated_required"] is False
    assert gave_up_payload["paragraph_completed"] is False

    attempt_after_give_up = submit_block(client, headers, remaining[0], answer_map)
    assert attempt_after_give_up.status_code == 409, attempt_after_give_up.text

    last_response = client.post(f"/api/blocks/{remaining[1]['id']}/give-up", headers=headers)
    assert last_response.status_code == 201
    last_payload = last_response.json()
    assert last_payload["paragraph_completed"] is True
    assert last_payload["next_paragraph_id"] == paragraph2["paragraph_id"]

    paragraph1_done = client.get(
        f"/api/paragraphs/{paragraph1['paragraph_id']}/test", headers=headers
    )
    assert paragraph1_done.status_code == 200
    assert paragraph1_done.json()["completed"] is True
    assert paragraph1_done.json()["blocks"] == []

    # Второй параграф разблокирован.
    second_test = client.get(f"/api/paragraphs/{paragraph2['paragraph_id']}/test", headers=headers)
    assert second_test.status_code == 200, second_test.text
    assert len(second_test.json()["blocks"]) == 3

    # Завершаем второй параграф сдачей всех абзацев.
    progress_mid = client.get(f"/api/chapters/{chapter_id}/progress", headers=headers).json()
    first_state, second_state = _paragraphs(progress_mid)
    assert first_state["completed"] is True
    assert second_state["unlocked"] is True
    for block in second_state["blocks"]:
        response = client.post(f"/api/blocks/{block['block_id']}/give-up", headers=headers)
        assert response.status_code == 201, response.text

    final_progress = client.get(f"/api/chapters/{chapter_id}/progress", headers=headers)
    assert final_progress.status_code == 200
    final_payload = final_progress.json()
    assert final_payload["chapter_completed"] is True
    assert final_payload["final_ready"] is True
    assert final_payload["final_blocked_reason"] is None
    assert final_payload["threshold"] == 0.7
    assert user["login"] == "ИС-21-05"


def test_incomplete_answers_return_422(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    client = make_client()
    headers, _ = register_student(client, "ИС-25", 1)
    progress = client.get(f"/api/chapters/{chapter_id}/progress", headers=headers).json()
    paragraph1, _ = _paragraphs(progress)
    block = first_block_test(client, headers, paragraph1["paragraph_id"])
    questions = block["questions"]
    assert len(questions) >= 2

    partial_answers = [
        {"question_id": questions[0]["id"], "answer": answer_map[questions[0]["text"]]}
    ]
    subset = client.post(
        f"/api/blocks/{block['id']}/attempts",
        json={"answers": partial_answers},
        headers=headers,
    )
    assert subset.status_code == 422, subset.text

    extra_question = client.post(
        f"/api/blocks/{block['id']}/attempts",
        json={
            "answers": [
                {"question_id": question["id"], "answer": "ответ"} for question in questions
            ]
            + [{"question_id": 999999, "answer": "лишний"}]
        },
        headers=headers,
    )
    assert extra_question.status_code == 422, extra_question.text

    duplicate = client.post(
        f"/api/blocks/{block['id']}/attempts",
        json={
            "answers": [
                {"question_id": questions[0]["id"], "answer": "a"},
                {"question_id": questions[0]["id"], "answer": "b"},
            ]
        },
        headers=headers,
    )
    assert duplicate.status_code == 422, duplicate.text

    empty = client.post(
        f"/api/blocks/{block['id']}/attempts", json={"answers": []}, headers=headers
    )
    assert empty.status_code == 422, empty.text


def test_answer_log_contains_jsonl_records_for_each_answer(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
    settings_env: Path,
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    client = make_client()
    headers, user = register_student(client, "ИС-26", 2)
    progress = client.get(f"/api/chapters/{chapter_id}/progress", headers=headers).json()
    paragraph1, _ = _paragraphs(progress)
    block = first_block_test(client, headers, paragraph1["paragraph_id"])
    log_path = settings_env

    wrong_texts = {question["text"] for question in block["questions"]}
    first_attempt = submit_block(client, headers, block, answer_map, wrong_texts=wrong_texts)
    assert first_attempt.status_code == 201
    lines = read_log_lines(log_path)
    assert len(lines) == len(block["questions"])
    by_text = {line["question"]: line for line in lines}
    for question in block["questions"]:
        line = by_text[question["text"]]
        assert line["user"] == user["login"]
        assert line["question"] == question["text"]
        assert line["answer"] == "заведомо неверный ответ"
        assert line["is_correct"] is False
        assert line["mode"] == "paragraph"
        assert line["question_id"] == question["id"]

    raw_lines = [line for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(raw_lines) == len(block["questions"])
    for raw_line in raw_lines:
        parsed = json.loads(raw_line)
        for required in ("user", "question", "answer", "is_correct"):
            assert required in parsed

    second_attempt = submit_block(client, headers, block, answer_map)
    assert second_attempt.status_code == 201, second_attempt.text
    assert second_attempt.json()["passed"] is True
    lines_after = read_log_lines(log_path)
    assert len(lines_after) == 2 * len(block["questions"])
    new_lines = lines_after[len(block["questions"]) :]
    assert all(line["is_correct"] is True for line in new_lines)
    assert all(line["user"] == user["login"] for line in new_lines)
    for question in block["questions"]:
        matching = [line for line in new_lines if line["question_id"] == question["id"]]
        assert len(matching) == 1
        assert matching[0]["answer"] == answer_map[question["text"]]
