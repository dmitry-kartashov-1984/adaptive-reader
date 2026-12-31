"""Реестр метрик в формате Prometheus и запись HTTP-наблюдений."""

from __future__ import annotations

import threading
from typing import Any

HTTP_DURATION_BUCKETS = (0.05, 0.1, 0.3, 0.5, 1.0, 2.0, 5.0)

_METRIC_HELP: dict[str, str] = {
    "http_requests_total": "Всего HTTP-запросов по методу, пути и статусу.",
    "http_request_duration_seconds": "Длительность обработки HTTP-запроса в секундах.",
    "adaptive_reading_cache_requests_total": "Обращения к кешу по результату (hit/miss).",
    "adaptive_reading_cache_errors_total": "Ошибки основного бэкенда кеша.",
    "adaptive_reading_users_registered_total": "Регистрации пользователей.",
    "adaptive_reading_paragraph_attempts_total": "Попытки теста по абзацу по результату.",
    "adaptive_reading_blocks_given_up_total": "Отказы от прохождения абзаца.",
    "adaptive_reading_final_tests_completed_total": "Завершённые выходные тесты.",
    "adaptive_reading_outbox_events_total": "Созданные события outbox.",
    "adaptive_reading_notifications_total": "Доставки уведомлений по результату.",
    "adaptive_reading_outbox_events": "Текущее число событий outbox по состояниям.",
    "adaptive_reading_outbox_oldest_age_seconds": "Возраст самого старого события в очереди.",
    "adaptive_reading_cache_info": "Активный бэкенд кеша и признак деградации.",
}

_METRIC_TYPES: dict[str, str] = {
    "http_requests_total": "counter",
    "http_request_duration_seconds": "histogram",
    "adaptive_reading_cache_requests_total": "counter",
    "adaptive_reading_cache_errors_total": "counter",
    "adaptive_reading_users_registered_total": "counter",
    "adaptive_reading_paragraph_attempts_total": "counter",
    "adaptive_reading_blocks_given_up_total": "counter",
    "adaptive_reading_final_tests_completed_total": "counter",
    "adaptive_reading_outbox_events_total": "counter",
    "adaptive_reading_notifications_total": "counter",
    "adaptive_reading_outbox_events": "gauge",
    "adaptive_reading_outbox_oldest_age_seconds": "gauge",
    "adaptive_reading_cache_info": "gauge",
}


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _labels_text(labels: tuple[tuple[str, str], ...], extra: tuple[str, str] | None = None) -> str:
    parts = [f'{key}="{_escape_label(value)}"' for key, value in labels]
    if extra is not None:
        parts.append(f'{extra[0]}="{_escape_label(extra[1])}"')
    if not parts:
        return ""
    return "{" + ",".join(parts) + "}"


def _format_value(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.6f}".rstrip("0").rstrip(".")


LabelKey = tuple[tuple[str, str], ...]


class MetricsRegistry:
    """Потокобезопасный реестр счётчиков и гистограмм процесса."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, LabelKey], float] = {}
        self._histograms: dict[tuple[str, LabelKey], dict[str, Any]] = {}

    @staticmethod
    def _key(name: str, labels: dict[str, str] | None) -> LabelKey:
        return tuple(sorted((str(k), str(v)) for k, v in (labels or {}).items()))

    def inc(self, name: str, labels: dict[str, str] | None = None, amount: float = 1.0) -> None:
        key = (name, self._key(name, labels))
        with self._lock:
            self._counters[key] = self._counters.get(key, 0.0) + amount

    def counter_value(self, name: str, labels: dict[str, str] | None = None) -> float:
        key = (name, self._key(name, labels))
        with self._lock:
            return self._counters.get(key, 0.0)

    def observe(
        self,
        name: str,
        value: float,
        labels: dict[str, str] | None = None,
        *,
        buckets: tuple[float, ...] | None = None,
    ) -> None:
        bucket_bounds = buckets or HTTP_DURATION_BUCKETS
        key = (name, self._key(name, labels))
        with self._lock:
            entry = self._histograms.get(key)
            if entry is None:
                entry = {
                    "buckets": [0] * len(bucket_bounds),
                    "bounds": bucket_bounds,
                    "sum": 0.0,
                    "count": 0,
                }
                self._histograms[key] = entry
            for index, bound in enumerate(entry["bounds"]):
                if value <= bound:
                    entry["buckets"][index] += 1
            entry["sum"] += value
            entry["count"] += 1

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._histograms.clear()

    def render_prometheus(self) -> str:
        lines: list[str] = []
        with self._lock:
            counters = dict(self._counters)
            histograms = {
                key: {
                    "buckets": list(entry["buckets"]),
                    "bounds": entry["bounds"],
                    "sum": entry["sum"],
                    "count": entry["count"],
                }
                for key, entry in self._histograms.items()
            }

        emitted: set[str] = set()
        for (name, labels) in sorted(counters):
            if name not in emitted:
                emitted.add(name)
                lines.append(f"# HELP {name} {_METRIC_HELP.get(name, name)}")
                lines.append(f"# TYPE {name} {_METRIC_TYPES.get(name, 'counter')}")
            lines.append(f"{name}{_labels_text(labels)} {_format_value(counters[(name, labels)])}")

        for (name, labels) in sorted(histograms):
            entry = histograms[(name, labels)]
            if name not in emitted:
                emitted.add(name)
                lines.append(f"# HELP {name} {_METRIC_HELP.get(name, name)}")
                lines.append(f"# TYPE {name} {_METRIC_TYPES.get(name, 'histogram')}")
            cumulative = 0
            for bound, count in zip(entry["bounds"], entry["buckets"], strict=True):
                cumulative += count
                bucket_labels = _labels_text(labels, ("le", _format_value(bound)))
                lines.append(f"{name}_bucket{bucket_labels} {cumulative}")
            lines.append(f'{name}_bucket{_labels_text(labels, ("le", "+Inf"))} {entry["count"]}')
            lines.append(f"{name}_sum{_labels_text(labels)} {_format_value(entry['sum'])}")
            lines.append(f"{name}_count{_labels_text(labels)} {entry['count']}")
        return "\n".join(lines) + ("\n" if lines else "")


registry = MetricsRegistry()


def reset_metrics() -> None:
    registry.reset()


def render_gauge_lines(gauges: list[tuple[str, dict[str, str], float]]) -> str:
    """Дописывает gauge-метрики, собранные из БД на момент scrape."""

    if not gauges:
        return ""
    by_name: dict[str, list[tuple[dict[str, str], float]]] = {}
    for name, labels, value in gauges:
        by_name.setdefault(name, []).append((labels, value))
    lines: list[str] = []
    for name in sorted(by_name):
        lines.append(f"# HELP {name} {_METRIC_HELP.get(name, name)}")
        lines.append(f"# TYPE {name} {_METRIC_TYPES.get(name, 'gauge')}")
        for labels, value in sorted(by_name[name], key=lambda item: sorted(item[0].items())):
            label_key = tuple(sorted((str(k), str(v)) for k, v in labels.items()))
            lines.append(f"{name}{_labels_text(label_key)} {_format_value(value)}")
    return "\n".join(lines) + "\n"


def record_http_request(method: str, path: str, status_code: int, duration_seconds: float) -> None:
    registry.inc(
        "http_requests_total",
        {"method": method.upper(), "path": path, "status": str(status_code)},
    )
    registry.observe(
        "http_request_duration_seconds",
        duration_seconds,
        {"method": method.upper(), "path": path},
    )
