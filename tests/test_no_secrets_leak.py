"""Проверка, что API не раскрывает password_hash и key_hash."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from conftest import (
    admin_headers,
    first_block_test,
    register_student,
    seed_chapter_id,
    submit_block,
)
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.models import AnswerKey, Question, User


def _all_keys(payload: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(payload, dict):
        for key, value in payload.items():
            keys.add(str(key))
            keys.update(_all_keys(value))
    elif isinstance(payload, list):
        for item in payload:
            keys.update(_all_keys(item))
    return keys


def _forbidden_in(payload: Any, forbidden_values: set[str]) -> list[str]:
    raw = json.dumps(payload, ensure_ascii=False)
    return [value for value in forbidden_values if value and value in raw]


def test_no_password_or_key_hashes_leak_in_api_responses(
    make_client: Callable[[], TestClient],
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
) -> None:
    chapter_id = seed_chapter_id(session_factory)

    with session_factory() as session:
        user_hashes = {row.password_hash for row in session.query(User).all()}
        key_hashes = {row.key_hash for row in session.query(AnswerKey).all()}
        question_ids = [
            row.id for row in session.query(Question).filter(Question.is_final_base.is_(True)).all()
        ]
    assert user_hashes and key_hashes and question_ids

    client = make_client()
    headers, user = register_student(client, "ИС-51", 1, "secret123")
    admin = admin_headers(client)

    endpoints: list[tuple[str, dict[str, str] | None]] = [
        ("/api/auth/me", headers),
        ("/api/health", None),
        ("/api/chapters", headers),
        ("/api/chapters", admin),
        (f"/api/chapters/{chapter_id}", headers),
        (f"/api/chapters/{chapter_id}/progress", headers),
        (f"/api/chapters/{chapter_id}/analytics", headers),
        (f"/api/admin/chapters/{chapter_id}/structure", admin),
    ]
    for url, request_headers in endpoints:
        response = client.get(url, headers=request_headers)
        assert response.status_code == 200, f"{url}: {response.status_code} {response.text}"
        payload = response.json()
        keys = {key.lower() for key in _all_keys(payload)}
        for forbidden_key in ("password_hash", "key_hash"):
            assert forbidden_key not in keys, f"{url} содержит поле {forbidden_key}"
        assert _forbidden_in(payload, user_hashes) == [], url
        assert _forbidden_in(payload, key_hashes) == [], url

    with session_factory() as session:
        user_row = session.query(User).filter(User.login == user["login"]).first()
        assert user_row is not None
        assert user_row.password_hash not in json.dumps(user, ensure_ascii=False)

    progress = client.get(f"/api/chapters/{chapter_id}/progress", headers=headers).json()
    paragraph_id = progress["paragraphs"][0]["paragraph_id"]
    block = first_block_test(client, headers, paragraph_id)

    paragraph_test = client.get(f"/api/paragraphs/{paragraph_id}/test", headers=headers)
    assert paragraph_test.status_code == 200
    test_payload = paragraph_test.json()
    assert _forbidden_in(test_payload, key_hashes) == []
    for item in test_payload["blocks"]:
        for question in item["questions"]:
            assert set(question) == {"id", "position", "text"}

    attempt = submit_block(client, headers, block, answer_map)
    assert attempt.status_code == 201
    assert _forbidden_in(attempt.json(), key_hashes) == []
    assert _forbidden_in(attempt.json(), user_hashes) == []

    admin_create = client.post(
        "/api/admin/chapters",
        json={"title": "Глава проверки утечек"},
        headers=admin,
    )
    assert admin_create.status_code == 201
    assert _forbidden_in(admin_create.json(), user_hashes) == []
    assert _forbidden_in(admin_create.json(), key_hashes) == []
