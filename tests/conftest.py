"""Общие фикстуры и помощники для pytest-тестов Adaptive Reader."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Generator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# Тестовые настройки задаются ДО импорта приложения (см. app/config.py).
os.environ["SECRET_KEY"] = "pytest-secret-key-0123456789abcdef"
os.environ["HASH_ITERATIONS"] = "1000"
os.environ["PASS_THRESHOLD"] = "0.7"
os.environ["FIRST_FINAL_SECONDS"] = "900"
os.environ["ADMIN_PASSWORD"] = "AdminTest123"
os.environ["ADMIN_LOGIN"] = "admin"
os.environ["ENVIRONMENT"] = "test"

ADMIN_LOGIN = "admin"
ADMIN_PASSWORD = "AdminTest123"


def load_answer_map() -> dict[str, str]:
    """Отображение текста вопроса из seed_content.json -> эталонный ключ ответа."""

    from app.seed import load_seed_data

    data = load_seed_data()
    mapping: dict[str, str] = {}
    for paragraph in data["paragraphs"]:
        for block in paragraph["blocks"]:
            for question in block["questions"]:
                mapping[question["text"]] = question["answer_key"]
    return mapping


@pytest.fixture(scope="session")
def db_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    """URL тестовой БД: TEST_DATABASE_URL (Postgres) или временный SQLite-файл."""

    external = os.environ.get("TEST_DATABASE_URL")
    if external:
        return external
    path = tmp_path_factory.mktemp("database") / "test_adaptive_reader.db"
    return f"sqlite:///{path.as_posix()}"


def _clear_external_redis_cache() -> None:
    """Очищает ключи кеша в тестовом Redis перед/после теста."""

    url = os.environ.get("TEST_REDIS_URL", "")
    if not url:
        return
    try:
        import redis

        client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_timeout=1.0,
            socket_connect_timeout=1.0,
        )
        prefix = os.environ.get("CACHE_KEY_PREFIX", "ar:cache")
        keys = list(client.scan_iter(match=f"{prefix}:*"))
        if keys:
            client.delete(*keys)
        client.close()
    except Exception:  # noqa: BLE001 - очистка тестового Redis не должна ронять фикстуру
        pass


@pytest.fixture(autouse=True)
def settings_env(
    tmp_path: Path,
    db_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[Path, None, None]:
    """Изолированное окружение и сброс кешей настроек/движков на каждый тест."""

    log_path = tmp_path / "answers.jsonl"
    notifications_log_path = tmp_path / "notifications.jsonl"
    external_redis = os.environ.get("TEST_REDIS_URL", "")
    force_redis = bool(external_redis) and os.environ.get("TEST_FORCE_REDIS") == "true"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("ANSWER_LOG_PATH", str(log_path))
    monkeypatch.setenv("NOTIFICATIONS_LOG_PATH", str(notifications_log_path))
    if external_redis:
        monkeypatch.setenv("REDIS_URL", external_redis)
        monkeypatch.setenv("CACHE_BACKEND", "auto")
        monkeypatch.setenv("FORCE_REDIS", "true" if force_redis else "false")
    else:
        monkeypatch.setenv("REDIS_URL", "")
        monkeypatch.setenv("CACHE_BACKEND", "memory")
        monkeypatch.setenv("FORCE_REDIS", "false")
    monkeypatch.setenv("SECRET_KEY", "pytest-secret-key-0123456789abcdef")
    monkeypatch.setenv("HASH_ITERATIONS", "1000")
    monkeypatch.setenv("PASS_THRESHOLD", "0.7")
    monkeypatch.setenv("FIRST_FINAL_SECONDS", "900")
    monkeypatch.setenv("ADMIN_PASSWORD", ADMIN_PASSWORD)
    monkeypatch.setenv("ADMIN_LOGIN", ADMIN_LOGIN)
    monkeypatch.setenv("ENVIRONMENT", "test")

    from app.config import get_settings
    from app.database import clear_database_caches
    from app.services.cache import reset_cache
    from app.services.metrics import reset_metrics

    _clear_external_redis_cache()
    get_settings.cache_clear()
    clear_database_caches()
    reset_cache()
    reset_metrics()
    yield log_path
    get_settings.cache_clear()
    clear_database_caches()
    reset_cache()
    reset_metrics()
    _clear_external_redis_cache()


@pytest.fixture()
def engine(settings_env: Path, db_url: str) -> Generator[Engine, None, None]:
    """Чистая схема БД для каждого теста: drop_all / create_all."""

    from app import models  # noqa: F401  (регистрирует модели в metadata)
    from app.database import Base, create_db_engine

    engine = create_db_engine(db_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


@pytest.fixture()
def seeded(session_factory: sessionmaker[Session]) -> dict[str, Any]:
    """Сидовая глава и администратор admin / AdminTest123."""

    from app.seed import load_seed_data, seed_database

    with session_factory() as session:
        summary = seed_database(
            session,
            data=load_seed_data(),
            create_admin=True,
            admin_login=ADMIN_LOGIN,
            admin_password=ADMIN_PASSWORD,
        )
    return summary


@pytest.fixture()
def make_client(
    settings_env: Path,
    engine: Engine,
    session_factory: sessionmaker[Session],
    seeded: dict[str, Any],
) -> Generator[Callable[[], TestClient], None, None]:
    """Фабрика изолированных TestClient с переопределённым get_db."""

    from app.database import get_db
    from app.main import create_app

    application = create_app()

    def override_get_db() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    application.dependency_overrides[get_db] = override_get_db

    clients: list[TestClient] = []

    def factory() -> TestClient:
        client = TestClient(application)
        clients.append(client)
        return client

    try:
        yield factory
    finally:
        for client in clients:
            client.close()
        application.dependency_overrides.clear()


@pytest.fixture()
def client(make_client: Callable[[], TestClient]) -> TestClient:
    return make_client()


@pytest.fixture()
def answer_map() -> dict[str, str]:
    return load_answer_map()


def auth_headers(client: TestClient, login: str, password: str) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"login": login, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def register_student(
    client: TestClient,
    group_no: str = "ИС-21",
    list_no: int = 5,
    password: str = "secret123",
) -> tuple[dict[str, str], dict[str, Any]]:
    response = client.post(
        "/api/auth/register",
        json={"group_no": group_no, "list_no": list_no, "password": password},
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    return {"Authorization": f"Bearer {payload['access_token']}"}, payload["user"]


def admin_headers(client: TestClient) -> dict[str, str]:
    return auth_headers(client, ADMIN_LOGIN, ADMIN_PASSWORD)


def seed_chapter_id(session_factory: sessionmaker[Session]) -> int:
    from sqlalchemy import select

    from app.models import Chapter

    with session_factory() as session:
        chapter = session.scalars(select(Chapter).order_by(Chapter.id)).first()
        assert chapter is not None
        return chapter.id


def submit_block(
    client: TestClient,
    headers: dict[str, str],
    block: dict[str, Any],
    answer_map: dict[str, str],
    *,
    wrong_texts: set[str] | None = None,
):
    wrong_texts = wrong_texts or set()
    answers = [
        {
            "question_id": question["id"],
            "answer": "заведомо неверный ответ"
            if question["text"] in wrong_texts
            else answer_map[question["text"]],
        }
        for question in block["questions"]
    ]
    return client.post(
        f"/api/blocks/{block['id']}/attempts",
        json={"answers": answers},
        headers=headers,
    )


def complete_chapter(
    client: TestClient,
    headers: dict[str, str],
    chapter_id: int,
    answer_map: dict[str, str],
    *,
    wrong_texts_by_block: dict[int, set[str]] | None = None,
) -> None:
    """Проходит все абзацы главы за один заход, отвечая верно (кроме указанных)."""

    wrong_texts_by_block = wrong_texts_by_block or {}
    progress = client.get(f"/api/chapters/{chapter_id}/progress", headers=headers)
    assert progress.status_code == 200, progress.text
    for paragraph in sorted(progress.json()["paragraphs"], key=lambda item: item["position"]):
        test_response = client.get(
            f"/api/paragraphs/{paragraph['paragraph_id']}/test", headers=headers
        )
        assert test_response.status_code == 200, test_response.text
        payload = test_response.json()
        if payload["completed"]:
            continue
        for block in payload["blocks"]:
            response = submit_block(
                client,
                headers,
                block,
                answer_map,
                wrong_texts=wrong_texts_by_block.get(block["id"]),
            )
            assert response.status_code == 201, response.text
            assert response.json()["passed"] is True, response.json()
    final_progress = client.get(f"/api/chapters/{chapter_id}/progress", headers=headers)
    assert final_progress.status_code == 200, final_progress.text
    assert final_progress.json()["chapter_completed"] is True, final_progress.json()


def first_block_test(
    client: TestClient,
    headers: dict[str, str],
    paragraph_id: int,
) -> dict[str, Any]:
    response = client.get(f"/api/paragraphs/{paragraph_id}/test", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["blocks"], payload
    return payload["blocks"][0]


def parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def read_log_lines(log_path: Path) -> list[dict[str, Any]]:
    if not log_path.exists():
        return []
    lines = [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return lines
