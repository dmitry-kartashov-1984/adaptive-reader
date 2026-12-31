"""Слой кеширования: Redis cache-aside с TTL или локальный TTL-кеш в памяти."""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import ContentState
from ..timeutils import utcnow
from .metrics import registry

logger = logging.getLogger(__name__)

_DEGRADE_RETRY_SECONDS = 30.0


class MemoryTTLCache:
    """Потокобезопасный TTL-кеш в памяти процесса (фолбэк и локальный режим)."""

    backend = "memory"

    def __init__(self, max_items: int = 1024) -> None:
        self._store: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()
        self._max_items = max_items

    def ping(self) -> bool:
        return True

    def get(self, key: str) -> str | None:
        with self._lock:
            item = self._store.get(key)
            if item is None:
                return None
            expires_at, value = item
            if expires_at <= time.monotonic():
                self._store.pop(key, None)
                return None
            return value

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        with self._lock:
            now = time.monotonic()
            if len(self._store) >= self._max_items and key not in self._store:
                expired = [k for k, (expires_at, _) in self._store.items() if expires_at <= now]
                for expired_key in expired:
                    self._store.pop(expired_key, None)
                if len(self._store) >= self._max_items:
                    oldest = min(self._store, key=lambda k: self._store[k][0])
                    self._store.pop(oldest, None)
            self._store[key] = (now + ttl_seconds, value)

    def delete(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


class RedisTTLCache:
    """Redis-бэкенд с короткими сетевыми таймаутами (без зависания запросов)."""

    backend = "redis"

    def __init__(self, url: str, prefix: str) -> None:
        import redis

        self._client = redis.Redis.from_url(
            url,
            socket_timeout=1.0,
            socket_connect_timeout=1.0,
            decode_responses=True,
        )
        self._prefix = prefix

    def _full(self, key: str) -> str:
        return f"{self._prefix}:{key}"

    def ping(self) -> bool:
        return bool(self._client.ping())

    def get(self, key: str) -> str | None:
        return self._client.get(self._full(key))

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._client.set(self._full(key), value, ex=ttl_seconds)

    def delete(self, key: str) -> None:
        self._client.delete(self._full(key))

    def clear(self) -> None:
        keys = list(self._client.scan_iter(match=f"{self._prefix}:*"))
        if keys:
            self._client.delete(*keys)


class CacheFacade:
    """Ценда за основным бэкендом: метрики, деградация и фолбэк в память."""

    def __init__(
        self,
        primary: MemoryTTLCache | RedisTTLCache,
        fallback: MemoryTTLCache,
        *,
        configured_backend: str,
        degraded: bool = False,
        degrade_reason: str | None = None,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.configured_backend = configured_backend
        self._degraded = degraded
        self._degrade_reason = degrade_reason
        self._retry_at = time.monotonic() + _DEGRADE_RETRY_SECONDS if degraded else 0.0
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.sets = 0
        self.errors = 0

    @property
    def backend(self) -> str:
        return self.configured_backend

    @property
    def active_backend(self) -> str:
        if not self._degraded:
            return self.primary.backend
        if time.monotonic() >= self._retry_at:
            return self.primary.backend
        return self.fallback.backend

    @property
    def degraded(self) -> bool:
        return self._degraded

    @property
    def degrade_reason(self) -> str | None:
        return self._degrade_reason

    def _choose_backend(self) -> tuple[MemoryTTLCache | RedisTTLCache, bool]:
        if not self._degraded:
            return self.primary, False
        if time.monotonic() >= self._retry_at:
            return self.primary, True
        return self.fallback, False

    def _handle_error(self, exc: Exception) -> None:
        with self._lock:
            self.errors += 1
            self._degraded = True
            self._degrade_reason = str(exc)[:300]
            self._retry_at = time.monotonic() + _DEGRADE_RETRY_SECONDS
        registry.inc("adaptive_reading_cache_errors_total")
        logger.warning("Основной бэкенд кеша недоступен: %s", exc)

    def get_json(self, key: str) -> Any | None:
        backend, trying_primary = self._choose_backend()
        raw: str | None = None
        try:
            raw = backend.get(key)
            if trying_primary and self._degraded:
                with self._lock:
                    self._degraded = False
                    self._degrade_reason = None
        except Exception as exc:  # noqa: BLE001 - деградация кеша не должна ломать запрос
            self._handle_error(exc)
            try:
                raw = self.fallback.get(key)
            except Exception:  # noqa: BLE001
                raw = None
        if raw is None:
            self.misses += 1
            registry.inc("adaptive_reading_cache_requests_total", {"result": "miss"})
            return None
        try:
            value = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            self.misses += 1
            registry.inc("adaptive_reading_cache_requests_total", {"result": "miss"})
            return None
        self.hits += 1
        registry.inc("adaptive_reading_cache_requests_total", {"result": "hit"})
        return value

    def set_json(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        ttl = ttl_seconds or get_settings().cache_ttl_seconds
        try:
            payload = json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return
        backend, trying_primary = self._choose_backend()
        try:
            backend.set(key, payload, ttl)
            if trying_primary and self._degraded:
                with self._lock:
                    self._degraded = False
                    self._degrade_reason = None
            self.sets += 1
        except Exception as exc:  # noqa: BLE001
            self._handle_error(exc)
            try:
                self.fallback.set(key, payload, ttl)
                self.sets += 1
            except Exception:  # noqa: BLE001
                pass

    def delete(self, key: str) -> None:
        try:
            self.primary.delete(key)
        except Exception as exc:  # noqa: BLE001
            self._handle_error(exc)
        try:
            self.fallback.delete(key)
        except Exception:  # noqa: BLE001
            pass

    def clear(self) -> None:
        try:
            self.primary.clear()
        except Exception:  # noqa: BLE001
            pass
        self.fallback.clear()

    def stats(self) -> dict[str, Any]:
        total = self.hits + self.misses
        return {
            "backend": self.configured_backend,
            "active_backend": self.active_backend,
            "degraded": self._degraded,
            "degrade_reason": self._degrade_reason,
            "ttl_seconds": get_settings().cache_ttl_seconds,
            "hits": self.hits,
            "misses": self.misses,
            "sets": self.sets,
            "errors": self.errors,
            "hit_rate": round(self.hits / total, 4) if total else 0.0,
        }


_cache: CacheFacade | None = None
_cache_signature: tuple[object, ...] | None = None
_cache_lock = threading.Lock()


def _signature(settings: Any) -> tuple[object, ...]:
    mode = settings.cache_backend
    url = (settings.redis_url or "").strip()
    use_redis = mode == "redis" or (mode == "auto" and bool(url))
    return (
        use_redis,
        url if use_redis else "",
        settings.cache_key_prefix,
        settings.force_redis,
        settings.cache_ttl_seconds,
    )


def _build_primary(settings: Any, use_redis: bool, url: str) -> tuple[Any, bool, str | None]:
    if not use_redis:
        return MemoryTTLCache(), False, None
    if not url:
        if settings.force_redis or settings.cache_backend == "redis":
            raise RuntimeError("Кеш Redis включён, но REDIS_URL не задан")
        return MemoryTTLCache(), False, None
    primary: RedisTTLCache | None = None
    try:
        primary = RedisTTLCache(url, settings.cache_key_prefix)
        primary.ping()
        return primary, False, None
    except Exception as exc:  # noqa: BLE001
        if settings.force_redis:
            raise RuntimeError(f"FORCE_REDIS=true, но Redis недоступен: {exc}") from exc
        logger.warning("Redis недоступен (%s); используется локальный TTL-кеш", exc)
        fallback_primary = primary if primary is not None else MemoryTTLCache()
        return fallback_primary, True, str(exc)[:300]


def get_cache() -> CacheFacade:
    global _cache, _cache_signature
    settings = get_settings()
    signature = _signature(settings)
    with _cache_lock:
        if _cache is not None and _cache_signature == signature:
            return _cache
        use_redis = bool(signature[0])
        url = str(signature[1])
        primary, degraded, reason = _build_primary(settings, use_redis, url)
        facade = CacheFacade(
            primary,
            MemoryTTLCache(),
            configured_backend="redis" if use_redis else "memory",
            degraded=degraded,
            degrade_reason=reason,
        )
        if facade.degraded:
            facade.errors = 1
            registry.inc("adaptive_reading_cache_errors_total")
        _cache = facade
        _cache_signature = signature
        return _cache


def reset_cache() -> None:
    """Сбрасывает фасад кеша (используется в тестах)."""

    global _cache, _cache_signature
    with _cache_lock:
        _cache = None
        _cache_signature = None


def chapter_key(chapter_id: int, version: int, *, include_unpublished: bool) -> str:
    scope = "admin" if include_unpublished else "public"
    return f"chapter:{chapter_id}:{scope}:v{version}"


def chapter_list_key(
    page: int, size: int, version: int, *, include_unpublished: bool
) -> str:
    scope = "admin" if include_unpublished else "public"
    return f"chapters:{scope}:p{page}:s{size}:v{version}"


def get_content_version(db: Session) -> int:
    value = db.scalar(select(ContentState.version).where(ContentState.id == 1))
    return int(value) if value is not None else 1


def bump_content_version(db: Session) -> int:
    """Увеличивает версию контента в текущей транзакции (без commit)."""

    state = db.get(ContentState, 1)
    if state is None:
        state = ContentState(id=1, version=1, updated_at=utcnow())
        db.add(state)
        db.flush()
    state.version = int(state.version) + 1
    state.updated_at = utcnow()
    return state.version
