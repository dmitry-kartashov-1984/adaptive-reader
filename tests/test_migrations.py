"""Тест миграций Alembic: upgrade head на чистом SQLite и отсутствие расхождений."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import inspect

from alembic import command
from alembic.config import Config

BASE_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_DIR = BASE_DIR / "alembic"

EXPECTED_TABLES = {
    "users",
    "chapters",
    "paragraphs",
    "blocks",
    "questions",
    "answer_keys",
    "block_attempts",
    "block_answers",
    "final_runs",
    "final_questions",
    "final_answers",
    "content_state",
    "outbox_events",
    "notification_deliveries",
    "sli_minute_buckets",
}


def test_alembic_upgrade_head_and_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    # env.py читает DATABASE_URL из окружения; также подстрахуем alembic.ini.
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("SECRET_KEY", "pytest-secret-key-0123456789abcdef")
    monkeypatch.setenv("HASH_ITERATIONS", "1000")
    monkeypatch.chdir(BASE_DIR)

    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    config.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(config, "head")

    assert db_file.exists()
    engine = __import__("sqlalchemy").create_engine(db_url)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    assert EXPECTED_TABLES <= tables
    assert "alembic_version" in tables

    # alembic check: расхождений между моделями и схемой нет.
    command.check(config)
