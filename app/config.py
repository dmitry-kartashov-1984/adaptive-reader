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

    # Кеш (занятие 12): Redis при REDIS_URL, иначе локальный TTL-кеш в памяти.
    redis_url: str | None = None
    cache_backend: Literal["auto", "redis", "memory"] = "auto"
    cache_ttl_seconds: int = Field(default=300, ge=1)
    cache_key_prefix: str = "ar:cache"
    force_redis: bool = False

    # Очередь фоновых уведомлений: transactional outbox, повторы, DLQ.
    outbox_max_attempts: int = Field(default=5, ge=1)
    outbox_retry_base_seconds: int = Field(default=10, ge=1)
    outbox_retry_max_seconds: int = Field(default=600, ge=1)
    outbox_lease_seconds: int = Field(default=60, ge=1)
    outbox_batch_size: int = Field(default=50, ge=1)
    notifications_log_path: str = "logs/notifications.jsonl"

    # SLO и окно расчёта (занятие 12).
    slo_window_days: int = Field(default=28, ge=1)
    slo_availability_target: float = Field(default=0.999, gt=0.0, le=1.0)
    slo_latency_ms: int = Field(default=300, ge=1)
    slo_latency_target: float = Field(default=0.99, gt=0.0, le=1.0)
    slo_outbox_max_age_seconds: int = Field(default=120, ge=1)
    slo_delivery_success_target: float = Field(default=0.99, gt=0.0, le=1.0)
    slo_delivery_within_seconds: int = Field(default=60, ge=1)
    sli_retention_days: int = Field(default=35, ge=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
