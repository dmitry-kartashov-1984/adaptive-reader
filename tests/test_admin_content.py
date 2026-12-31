"""Тесты админ-модуля: RBAC, главы, параграфы, абзацы, вопросы и ключи, пагинация."""

from __future__ import annotations

import json
from typing import Any

from conftest import (
    admin_headers,
    first_block_test,
    register_student,
    seed_chapter_id,
    submit_block,
)
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import AnswerKey, Question
from app.security import normalize_answer, verify_secret

QUESTION_KEYS = {
    "id",
    "block_id",
    "position",
    "text",
    "semantic_group",
    "is_final_base",
    "has_key",
}


def create_chapter(client: TestClient, headers: dict[str, str], title: str, **extra: Any) -> dict:
    response = client.post(
        "/api/admin/chapters",
        json={"title": title, "description": "Описание", **extra},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_paragraph(
    client: TestClient, headers: dict[str, str], chapter_id: int, title: str
) -> dict:
    response = client.post(
        f"/api/admin/chapters/{chapter_id}/paragraphs",
        json={"title": title},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_block(
    client: TestClient,
    headers: dict[str, str],
    paragraph_id: int,
    *,
    title: str = "Абзац",
    difficulty: int | None = None,
) -> dict:
    payload: dict[str, Any] = {
        "title": title,
        "text": "Достаточно длинный текст абзаца для теста.",
    }
    if difficulty is not None:
        payload["difficulty"] = difficulty
    return client.post(
        f"/api/admin/paragraphs/{paragraph_id}/blocks", json=payload, headers=headers
    )


def create_question(
    client: TestClient,
    headers: dict[str, str],
    block_id: int,
    *,
    text: str = "Тестовый вопрос?",
    answer_key: str = "Эталонный ответ",
    semantic_group: str = "test-group",
    is_final_base: bool = False,
) -> dict:
    response = client.post(
        f"/api/admin/blocks/{block_id}/questions",
        json={
            "text": text,
            "answer_key": answer_key,
            "semantic_group": semantic_group,
            "is_final_base": is_final_base,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_student_gets_403_on_admin_endpoints(
    make_client: Any,
    session_factory: sessionmaker[Session],
) -> None:
    chapter_id = seed_chapter_id(session_factory)
    student_client = make_client()
    student = register_student(student_client, "ИС-22", 1)[0]

    structure = student_client.get(f"/api/admin/chapters/{chapter_id}/structure", headers=student)
    assert structure.status_code == 403, structure.text
    created = student_client.post(
        "/api/admin/chapters", json={"title": "Чужая глава"}, headers=student
    )
    assert created.status_code == 403

    anonymous = make_client()
    assert anonymous.get(f"/api/admin/chapters/{chapter_id}/structure").status_code == 401


def test_chapter_paragraphs_and_increasing_block_difficulty(client: TestClient) -> None:
    admin = admin_headers(client)
    chapter = create_chapter(client, admin, "Глава админ-теста")
    chapter_id = chapter["id"]
    assert chapter["paragraphs"] == []

    paragraph1 = create_paragraph(client, admin, chapter_id, "Первый параграф")
    paragraph2 = create_paragraph(client, admin, chapter_id, "Второй параграф")
    assert (paragraph1["position"], paragraph2["position"]) == (1, 2)

    third = client.post(
        f"/api/admin/chapters/{chapter_id}/paragraphs",
        json={"title": "Третий лишний"},
        headers=admin,
    )
    assert third.status_code == 409, third.text

    block1 = create_block(client, admin, paragraph1["id"], title="Абзац 1", difficulty=2)
    assert block1.status_code == 201, block1.text
    assert block1.json()["difficulty"] == 2
    assert block1.json()["position"] == 1

    lower = create_block(client, admin, paragraph1["id"], title="Ниже", difficulty=1)
    assert lower.status_code == 422, lower.text

    equal = create_block(client, admin, paragraph1["id"], title="Равно", difficulty=2)
    assert equal.status_code == 422, equal.text

    auto = create_block(client, admin, paragraph1["id"], title="Авто")
    assert auto.status_code == 201, auto.text
    assert auto.json()["difficulty"] == 3
    assert auto.json()["position"] == 2

    embedded_lower = create_block(client, admin, paragraph1["id"], title="Ещё ниже", difficulty=2)
    assert embedded_lower.status_code == 422

    structure = client.get(f"/api/admin/chapters/{chapter_id}/structure", headers=admin)
    assert structure.status_code == 200
    blocks = structure.json()["paragraphs"][0]["blocks"]
    assert [block["difficulty"] for block in blocks] == [2, 3]


def test_question_key_hashing_patch_and_delete(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    admin = admin_headers(client)
    chapter = create_chapter(client, admin, "Глава вопросов")
    paragraph = create_paragraph(client, admin, chapter["id"], "Параграф")
    block = create_block(client, admin, paragraph["id"], title="Абзац", difficulty=1)
    assert block.status_code == 201
    block_id = block.json()["id"]

    created = create_question(
        client,
        admin,
        block_id,
        text="Как называется последовательность предписаний?",
        answer_key="Эталонный ответ",
        semantic_group="definition-group",
    )
    question_id = created["id"]
    assert set(created) == QUESTION_KEYS
    assert created["has_key"] is True
    assert created["is_final_base"] is False
    assert created["position"] == 1
    serialized = json.dumps(created, ensure_ascii=False)
    assert "key_hash" not in serialized
    assert "answer_key" not in serialized
    assert "Эталонный ответ" not in serialized

    with session_factory() as session:
        stored = session.scalars(
            select(AnswerKey).where(AnswerKey.question_id == question_id)
        ).first()
        assert stored is not None
        first_hash = stored.key_hash
    assert first_hash != "эталонный ответ"
    assert first_hash.startswith("pbkdf2_sha256$1000$")
    assert verify_secret(normalize_answer("Эталонный ответ"), first_hash) is True
    assert verify_secret(normalize_answer("Другой ответ"), first_hash) is False

    listed = client.get(f"/api/admin/blocks/{block_id}/questions", headers=admin)
    assert listed.status_code == 200
    questions = listed.json()
    assert len(questions) == 1
    assert set(questions[0]) == QUESTION_KEYS
    assert "key_hash" not in json.dumps(questions, ensure_ascii=False)

    patched = client.patch(
        f"/api/admin/questions/{question_id}",
        json={"text": "Обновлённый вопрос?", "answer_key": "Новый ключ"},
        headers=admin,
    )
    assert patched.status_code == 200, patched.text
    patched_payload = patched.json()
    assert patched_payload["text"] == "Обновлённый вопрос?"
    assert set(patched_payload) == QUESTION_KEYS
    assert "Новый ключ" not in json.dumps(patched_payload, ensure_ascii=False)

    with session_factory() as session:
        updated = session.scalars(
            select(AnswerKey).where(AnswerKey.question_id == question_id)
        ).first()
        assert updated is not None
        second_hash = updated.key_hash
    assert second_hash != first_hash
    assert verify_secret(normalize_answer("Новый ключ"), second_hash) is True
    assert verify_secret(normalize_answer("Эталонный ответ"), second_hash) is False

    patched_flag = client.patch(
        f"/api/admin/questions/{question_id}",
        json={"is_final_base": True, "semantic_group": "other-group"},
        headers=admin,
    )
    assert patched_flag.status_code == 200
    assert patched_flag.json()["is_final_base"] is True
    assert patched_flag.json()["semantic_group"] == "other-group"
    assert patched_flag.json()["has_key"] is True

    deleted = client.delete(f"/api/admin/questions/{question_id}", headers=admin)
    assert deleted.status_code == 204, deleted.text
    with session_factory() as session:
        assert session.get(Question, question_id) is None
        assert (
            session.scalars(select(AnswerKey).where(AnswerKey.question_id == question_id)).first()
            is None
        )
    missing_delete = client.delete(f"/api/admin/questions/{question_id}", headers=admin)
    assert missing_delete.status_code == 404


def test_chapters_pagination_and_visibility(
    make_client: Any,
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    create_chapter(client, admin, "Дополнительная глава A")
    create_chapter(client, admin, "Скрытая глава B", is_published=False)

    page1 = client.get("/api/chapters", params={"page": 1, "size": 2}, headers=admin)
    assert page1.status_code == 200, page1.text
    payload1 = page1.json()
    assert payload1["total"] == 3
    assert payload1["page"] == 1
    assert payload1["size"] == 2
    assert payload1["pages"] == 2
    assert len(payload1["items"]) == 2

    page2 = client.get("/api/chapters", params={"page": 2, "size": 2}, headers=admin)
    assert page2.status_code == 200
    payload2 = page2.json()
    assert len(payload2["items"]) == 1
    assert payload2["total"] == 3
    ids = [item["id"] for item in payload1["items"] + payload2["items"]]
    assert ids == sorted(ids)
    assert len(set(ids)) == 3

    student_client = make_client()
    student = register_student(student_client, "ИС-23", 2)[0]
    student_list = student_client.get(
        "/api/chapters", params={"page": 1, "size": 10}, headers=student
    )
    assert student_list.status_code == 200
    student_payload = student_list.json()
    assert student_payload["total"] == 2
    titles = {item["title"] for item in student_payload["items"]}
    assert "Скрытая глава B" not in titles
    assert "Дополнительная глава A" in titles


def test_delete_chapter_without_and_with_history(
    make_client: Any,
    client: TestClient,
    session_factory: sessionmaker[Session],
    answer_map: dict[str, str],
) -> None:
    admin = admin_headers(client)
    chapter = create_chapter(client, admin, "Удаляемая глава")
    chapter_id = chapter["id"]
    paragraph = create_paragraph(client, admin, chapter_id, "Параграф")
    block = create_block(client, admin, paragraph["id"], title="Абзац", difficulty=1)
    assert block.status_code == 201
    created_block = create_block(client, admin, paragraph["id"], title="Абзац 2", difficulty=2)
    assert created_block.status_code == 201

    deleted = client.delete(f"/api/admin/chapters/{chapter_id}", headers=admin)
    assert deleted.status_code == 204, deleted.text
    missing = client.get(f"/api/admin/chapters/{chapter_id}/structure", headers=admin)
    assert missing.status_code == 404

    seed_id = seed_chapter_id(session_factory)
    seed_structure = client.get(f"/api/admin/chapters/{seed_id}/structure", headers=admin)
    assert seed_structure.status_code == 200
    first_paragraph_id = seed_structure.json()["paragraphs"][0]["id"]

    student_client = make_client()
    student = register_student(student_client, "ИС-24", 3)[0]
    block_test = first_block_test(student_client, student, first_paragraph_id)
    attempt = submit_block(student_client, student, block_test, answer_map)
    assert attempt.status_code == 201, attempt.text

    conflict = client.delete(f"/api/admin/chapters/{seed_id}", headers=admin)
    assert conflict.status_code == 409, conflict.text
