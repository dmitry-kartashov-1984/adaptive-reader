"""Тесты аналитики и сервисных функций: Пирсон, цвета, эндпоинт аналитики."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from conftest import (
    complete_chapter,
    first_block_test,
    register_student,
    seed_chapter_id,
    submit_block,
)
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.services.analytics import pearson
from app.services.colors import NEUTRAL_COLOR, ratio_to_color


def test_pearson_known_values_and_edge_cases() -> None:
    assert pearson([1.0, 2.0, 3.0, 4.0], [2.0, 4.0, 6.0, 8.0]) == pytest.approx(1.0)
    assert pearson([1.0, 2.0, 3.0], [3.0, 2.0, 1.0]) == pytest.approx(-1.0)
    assert pearson([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) == pytest.approx(1.0)
    # Нулевая вариация — корреляция не определена.
    assert pearson([1.0, 1.0, 1.0], [1.0, 2.0, 3.0]) is None
    assert pearson([1.0, 2.0, 3.0], [5.0, 5.0, 5.0]) is None
    # Мало наблюдений или разная длина.
    assert pearson([], []) is None
    assert pearson([1.0], [2.0]) is None
    assert pearson([1.0, 2.0], [1.0]) is None


def test_ratio_to_color_scale() -> None:
    red = ratio_to_color(0)
    assert "hsl(0 " in red["background"]
    assert "hsl(0 " in red["border"]
    assert "hsl(0 " in red["text"]

    violet = ratio_to_color(1)
    assert "hsl(270 " in violet["background"]
    assert "hsl(270 " in violet["border"]
    assert "hsl(270 " in violet["text"]

    middle = ratio_to_color(0.5)
    assert "hsl(135 " in middle["background"]
    assert "hsl(135 " in middle["border"]
    assert "hsl(135 " in middle["text"]

    assert set(red) == {"background", "border", "text"}
    assert ratio_to_color(None) == NEUTRAL_COLOR
    assert ratio_to_color(-1) == red
    assert ratio_to_color(2) == violet


def test_chapter_analytics_with_different_attempt_counts(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    client = make_client()
    headers, _ = register_student(client, "ИС-41", 1)

    progress = client.get(f"/api/chapters/{chapter_id}/progress", headers=headers).json()
    paragraph1, paragraph2 = sorted(progress["paragraphs"], key=lambda item: item["position"])

    # Первый абзац первого параграфа: две попытки (сначала ниже порога, затем 5 из 6).
    block1 = first_block_test(client, headers, paragraph1["paragraph_id"])
    failed = submit_block(
        client,
        headers,
        block1,
        answer_map,
        wrong_texts={question["text"] for question in block1["questions"]},
    )
    assert failed.status_code == 201
    assert failed.json()["passed"] is False

    partial_wrong = {block1["questions"][0]["text"]}
    passed_partial = submit_block(client, headers, block1, answer_map, wrong_texts=partial_wrong)
    assert passed_partial.status_code == 201
    assert passed_partial.json()["passed"] is True
    assert passed_partial.json()["correct_count"] == 5

    # Остальные абзацы первого параграфа — по одной верной попытке.
    pending = client.get(
        f"/api/paragraphs/{paragraph1['paragraph_id']}/test", headers=headers
    ).json()["blocks"]
    assert len(pending) == 2
    for block in pending:
        response = submit_block(client, headers, block, answer_map)
        assert response.status_code == 201
        assert response.json()["passed"] is True

    # Второй параграф: по одной попытке, один абзац сдан (gave_up).
    paragraph2_test = client.get(
        f"/api/paragraphs/{paragraph2['paragraph_id']}/test", headers=headers
    )
    assert paragraph2_test.status_code == 200, paragraph2_test.text
    paragraph2_blocks = paragraph2_test.json()["blocks"]
    assert len(paragraph2_blocks) == 3
    for index, block in enumerate(paragraph2_blocks):
        if index == 0:
            response = client.post(f"/api/blocks/{block['id']}/give-up", headers=headers)
        else:
            response = submit_block(client, headers, block, answer_map)
        assert response.status_code == 201, response.text

    analytics = client.get(f"/api/chapters/{chapter_id}/analytics", headers=headers)
    assert analytics.status_code == 200, analytics.text
    payload = analytics.json()
    for field in (
        "chapter_id",
        "chapter_title",
        "threshold",
        "paragraphs",
        "blocks",
        "max_iterations",
        "iterations_flat",
        "summary",
        "correlation",
        "final_runs",
    ):
        assert field in payload
    assert payload["chapter_id"] == chapter_id
    assert payload["threshold"] == 0.7
    assert len(payload["paragraphs"]) == 2

    blocks = payload["blocks"]
    assert len(blocks) == 6
    blocks_by_id = {block["block_id"]: block for block in blocks}
    first_block_payload = blocks_by_id[block1["id"]]
    assert first_block_payload["attempts_count"] == 2
    assert len(first_block_payload["iterations"]) == 2
    assert [item["iteration"] for item in first_block_payload["iterations"]] == [1, 2]
    assert [item["passed"] for item in first_block_payload["iterations"]] == [False, True]
    colors = [item["color"] for item in first_block_payload["iterations"]]
    assert "hsl(0 " in colors[0]["background"]
    assert "hsl(" in colors[1]["background"]
    assert first_block_payload["first_ratio"] == 0.0
    assert first_block_payload["last_ratio"] == pytest.approx(5 / 6)
    assert first_block_payload["best_ratio"] == pytest.approx(5 / 6)
    assert set(first_block_payload["last_color"]) == {"background", "border", "text"}
    assert first_block_payload["status"] == "passed"

    attempts_counts = sorted(block["attempts_count"] for block in blocks)
    assert attempts_counts == [1, 1, 1, 1, 1, 2]
    assert payload["max_iterations"] == 2

    flat = payload["iterations_flat"]
    assert len(flat) == payload["summary"]["total_attempts"] == 7
    assert [item["attempt_no"] for item in flat] == list(range(1, 8))
    for item in flat:
        assert {
            "block_id",
            "iteration",
            "correct_count",
            "total_count",
            "correct_ratio",
            "passed",
            "gave_up",
            "completed_at",
            "color",
        } <= set(item)

    summary = payload["summary"]
    assert summary["blocks_total"] == 6
    assert summary["blocks_started"] == 6
    assert summary["blocks_passed"] == 5
    assert summary["blocks_gave_up"] == 1
    assert summary["blocks_not_started"] == 0
    assert summary["total_attempts"] == 7
    assert summary["chapter_completed"] is True
    assert summary["final_ready"] is True
    assert summary["final_blocked_reason"] is None

    correlation = payload["correlation"]
    for field in ("pearson_r", "n_blocks", "interpretation", "points", "cumulative"):
        assert field in correlation
    assert correlation["n_blocks"] == 6
    assert correlation["pearson_r"] is None or isinstance(correlation["pearson_r"], float)
    assert isinstance(correlation["points"], list) and len(correlation["points"]) == 6
    assert isinstance(correlation["cumulative"], list)
    assert correlation["cumulative"][0]["attempts"] == 2
    assert len(correlation["cumulative"]) == 6
    for entry in correlation["cumulative"]:
        assert "r" in entry
    assert isinstance(correlation["interpretation"], str) and correlation["interpretation"]

    assert payload["final_runs"] == []

    # Для этого сценария есть вариация: 6 абзацев, у одного 2 попытки и доля 5/6,
    # у остальных 1 попытка и доля 1.0 (одна из них — сдача 0.0).
    assert correlation["pearson_r"] is not None

    json.dumps(payload, ensure_ascii=False)


def test_foreign_final_run_returns_404(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    owner_client = make_client()
    owner = register_student(owner_client, "ИС-42", 1)[0]
    complete_chapter(owner_client, owner, chapter_id, answer_map)
    started = owner_client.post(f"/api/chapters/{chapter_id}/final/start", headers=owner)
    assert started.status_code == 201, started.text
    run_id = started.json()["run_id"]

    other_client = make_client()
    other = register_student(other_client, "ИС-43", 2)[0]
    foreign_state = other_client.get(f"/api/final-runs/{run_id}", headers=other)
    assert foreign_state.status_code == 404, foreign_state.text

    foreign_submit = other_client.post(
        f"/api/final-runs/{run_id}/submit", json={"answers": []}, headers=other
    )
    assert foreign_submit.status_code == 404, foreign_submit.text

    owner_state = owner_client.get(f"/api/final-runs/{run_id}", headers=owner)
    assert owner_state.status_code == 200, owner_state.text
    state_payload = owner_state.json()
    assert state_payload["run_id"] == run_id
    assert state_payload["status"] == "in_progress"
    assert state_payload["result"] is None
    assert len(state_payload["questions"]) == 12
    for item in state_payload["questions"]:
        assert set(item) == {"question_id", "position", "text"}


def test_analytics_for_other_chapter_404(
    client: TestClient,
    answer_map: dict[str, str],
) -> None:
    headers, _ = register_student(client, "ИС-44", 1)
    response = client.get("/api/chapters/999999/analytics", headers=headers)
    assert response.status_code == 404


def test_analytics_final_runs_field_present_after_final_start(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    client = make_client()
    headers, _ = register_student(client, "ИС-45", 1)
    complete_chapter(client, headers, chapter_id, answer_map)
    started = client.post(f"/api/chapters/{chapter_id}/final/start", headers=headers)
    assert started.status_code == 201, started.text

    analytics = client.get(f"/api/chapters/{chapter_id}/analytics", headers=headers)
    assert analytics.status_code == 200, analytics.text
    payload: dict[str, Any] = analytics.json()
    final_runs = payload["final_runs"]
    assert len(final_runs) == 1
    assert final_runs[0]["run_id"] == started.json()["run_id"]
    assert final_runs[0]["status"] == "in_progress"
    assert final_runs[0]["run_no"] == 1
