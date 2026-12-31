"""Бизнес-сервисы приложения."""

from .audit import get_log_path, log_answer, record_answers

__all__ = ["get_log_path", "log_answer", "record_answers"]
