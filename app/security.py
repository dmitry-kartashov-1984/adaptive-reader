"""Хеширование паролей и ключей ответов, подпись сессий, нормализация ответов."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import unicodedata

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .config import Settings

_PBKDF2_ALGORITHM = "pbkdf2_sha256"
_PBKDF2_SCHEME = "pbkdf2_sha256"
_WHITESPACE_RE = re.compile(r"\s+")
_LOGIN_GROUP_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁё_-]{1,20}")
_TRAILING_PUNCTUATION = ".,;:!?\"'«»„“”"


def hash_secret(secret: str, iterations: int) -> str:
    """Возвращает самодостаточный хеш вида pbkdf2_sha256$iters$salt$digest."""

    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, iterations)
    return f"{_PBKDF2_SCHEME}${iterations}${salt.hex()}${digest.hex()}"


def verify_secret(secret: str, stored_hash: str) -> bool:
    """Проверяет секрет по сохранённому хешу за постоянное время."""

    try:
        scheme, iterations_raw, salt_hex, digest_hex = stored_hash.split("$", 3)
        if scheme != _PBKDF2_ALGORITHM:
            return False
        iterations = int(iterations_raw)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, AttributeError):
        return False
    if iterations < 1 or not salt or not expected:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def normalize_login_group(group_no: str) -> str:
    """Нормализует номер группы для логина: пробелы становятся дефисами."""

    value = unicodedata.normalize("NFKC", group_no).strip()
    value = _WHITESPACE_RE.sub("-", value)
    return value


def is_valid_login_group(group_no: str) -> bool:
    return bool(_LOGIN_GROUP_RE.fullmatch(group_no))


def generate_login(group_no: str, list_no: int) -> str:
    """Логин = номер группы + номер в списке (например, ИС-21-05)."""

    return f"{normalize_login_group(group_no)}-{list_no:02d}"


def normalize_answer(value: str) -> str:
    """Нормализация текстового ответа перед хешированием и проверкой.

    Регистр, лишние пробелы, 'ё' и крайняя пунктуация не влияют на зачёт.
    """

    normalized = unicodedata.normalize("NFKC", value or "")
    normalized = normalized.casefold().replace("ё", "е")
    normalized = _WHITESPACE_RE.sub(" ", normalized).strip()
    normalized = normalized.strip(_TRAILING_PUNCTUATION + " ")
    return normalized


def make_session_token(user_id: int, settings: Settings) -> str:
    serializer = URLSafeTimedSerializer(settings.secret_key, salt="adaptive-reader-session")
    return serializer.dumps({"uid": user_id})


def read_session_token(token: str | None, settings: Settings) -> int | None:
    if not token:
        return None
    serializer = URLSafeTimedSerializer(settings.secret_key, salt="adaptive-reader-session")
    try:
        payload = serializer.loads(token, max_age=settings.session_max_age_seconds)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(payload, dict):
        return None
    user_id = payload.get("uid")
    return user_id if isinstance(user_id, int) else None
