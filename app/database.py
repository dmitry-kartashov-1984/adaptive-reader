"""Подключение к БД, фабрика сессий и декларативная база SQLAlchemy."""

from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache
from pathlib import Path

from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import get_settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _sqlite_on_connect(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def ensure_sqlite_dir(database_url: str) -> None:
    """Создаёт каталог для файловой SQLite-БД, если его ещё нет."""

    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        return
    Path(url.database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def create_db_engine(database_url: str) -> Engine:
    """Создаёт движок SQLAlchemy с корректными настройками для SQLite и PostgreSQL."""

    ensure_sqlite_dir(database_url)
    kwargs: dict[str, object] = {"pool_pre_ping": True, "future": True}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in database_url or database_url in {"sqlite://", "sqlite:///"}:
            kwargs["poolclass"] = StaticPool
    engine = create_engine(database_url, **kwargs)
    if url_is_sqlite(database_url):
        event.listen(engine, "connect", _sqlite_on_connect)
    return engine


def url_is_sqlite(database_url: str) -> bool:
    return make_url(database_url).get_backend_name() == "sqlite"


@lru_cache(maxsize=8)
def _engine_for_url(database_url: str) -> Engine:
    return create_db_engine(database_url)


@lru_cache(maxsize=8)
def _session_factory_for_url(database_url: str) -> sessionmaker[Session]:
    return sessionmaker(
        bind=_engine_for_url(database_url),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def get_engine() -> Engine:
    return _engine_for_url(get_settings().database_url)


def get_session_factory() -> sessionmaker[Session]:
    return _session_factory_for_url(get_settings().database_url)


def get_db() -> Generator[Session, None, None]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def clear_database_caches() -> None:
    """Сбрасывает кеши движков (используется в тестах и seed-скриптах)."""

    _engine_for_url.cache_clear()
    _session_factory_for_url.cache_clear()


# Удобный импорт для Alembic и тестов.
__all__ = [
    "Base",
    "Session",
    "clear_database_caches",
    "create_db_engine",
    "ensure_sqlite_dir",
    "get_db",
    "get_engine",
    "get_session_factory",
]
