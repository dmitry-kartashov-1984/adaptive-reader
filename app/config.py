"""Настройки приложения, читаемые из переменных окружения и файла .env."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Конфигурация. Секреты не имеют боевых значений по умолчанию."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Адаптивное чтение"
    environment: Literal["development", "production", "test"] = "development"

    database_url: str = "sqlite:///./data/adaptive_reader.db"
    secret_key: str = Field(min_length=16)
    cookie_name: str = "ar_session"
    cookie_secure: bool = False
    session_max_age_seconds: int = Field(default=604800, ge=60)

    pass_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    first_final_seconds: int = Field(default=900, gt=0)
    hash_iterations: int = Field(default=240_000, ge=1000)
    answer_log_path: str = "logs/answers.jsonl"

    admin_login: str = "admin"
    admin_password: str | None = None

    pages_default_size: int = Field(default=9, ge=1)
    pages_max_size: int = Field(default=50, ge=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
