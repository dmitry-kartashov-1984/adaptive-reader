"""Тесты авторизации: регистрация, вход, /me, logout, хеширование паролей."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from conftest import ADMIN_LOGIN, ADMIN_PASSWORD, auth_headers
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import User
from app.security import verify_secret


def test_register_returns_bearer_token_and_login(client: TestClient) -> None:
    response = client.post(
        "/api/auth/register",
        json={"group_no": "ИС-21", "list_no": 5, "password": "secret123"},
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["token_type"] == "bearer"
    assert payload["access_token"]
    user = payload["user"]
    assert user["login"] == "ИС-21-05"
    assert user["group_no"] == "ИС-21"
    assert user["list_no"] == 5
    assert user["is_admin"] is False
    assert "ar_session" in response.headers.get("set-cookie", "")


def test_bearer_token_works_for_me_and_chapters(client: TestClient) -> None:
    response = client.post(
        "/api/auth/register",
        json={"group_no": "ИС-21", "list_no": 5, "password": "secret123"},
    )
    token = response.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200, me.text
    assert me.json()["login"] == "ИС-21-05"

    chapters = client.get("/api/chapters", headers=headers)
    assert chapters.status_code == 200, chapters.text

    bad = client.get("/api/auth/me", headers={"Authorization": "Bearer broken-token"})
    assert bad.status_code == 401


def test_me_requires_authorization(client: TestClient) -> None:
    assert client.get("/api/auth/me").status_code == 401


def test_repeated_registration_returns_409(client: TestClient) -> None:
    first = client.post(
        "/api/auth/register",
        json={"group_no": "ИС-21", "list_no": 5, "password": "secret123"},
    )
    assert first.status_code == 201
    second = client.post(
        "/api/auth/register",
        json={"group_no": "ИС-21", "list_no": 5, "password": "otherpass"},
    )
    assert second.status_code == 409, second.text


def test_login_with_generated_login_and_wrong_password(
    make_client: Callable[[], TestClient],
) -> None:
    first = make_client()
    register = first.post(
        "/api/auth/register",
        json={"group_no": "ИС-21", "list_no": 5, "password": "secret123"},
    )
    assert register.status_code == 201

    other = make_client()
    good = other.post(
        "/api/auth/login",
        json={"login": "ИС-21-05", "password": "secret123"},
    )
    assert good.status_code == 200, good.text
    assert good.json()["user"]["login"] == "ИС-21-05"

    wrong = other.post(
        "/api/auth/login",
        json={"login": "ИС-21-05", "password": "wrong-password"},
    )
    assert wrong.status_code == 401

    unknown = other.post(
        "/api/auth/login",
        json={"login": "ИС-99-99", "password": "secret123"},
    )
    assert unknown.status_code == 401


def test_admin_login_uses_seed_credentials(client: TestClient) -> None:
    headers = auth_headers(client, ADMIN_LOGIN, ADMIN_PASSWORD)
    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["is_admin"] is True
    assert me.json()["login"] == ADMIN_LOGIN


def test_logout_clears_cookie(client: TestClient) -> None:
    client.post(
        "/api/auth/register",
        json={"group_no": "ИС-21", "list_no": 5, "password": "secret123"},
    )
    response = client.post("/api/auth/logout")
    assert response.status_code == 204
    set_cookie = response.headers.get("set-cookie", "")
    assert "ar_session=" in set_cookie
    assert "Max-Age=0" in set_cookie or "max-age=0" in set_cookie.lower()


def test_password_is_stored_as_verifiable_hash(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    response = client.post(
        "/api/auth/register",
        json={"group_no": "ИС-21", "list_no": 5, "password": "secret123"},
    )
    assert response.status_code == 201

    with session_factory() as session:
        user: User | None = session.scalars(select(User).where(User.login == "ИС-21-05")).first()
        assert user is not None
        stored = user.password_hash

    assert stored != "secret123"
    assert stored.startswith("pbkdf2_sha256$1000$")
    assert verify_secret("secret123", stored) is True
    assert verify_secret("secret124", stored) is False


def test_invalid_registration_payloads_return_422(client: TestClient) -> None:
    bad_payloads: list[dict[str, Any]] = [
        {"group_no": "ИС-21", "list_no": 5, "password": "123"},
        {"group_no": "ИС-21", "list_no": 0, "password": "secret123"},
        {"group_no": "ИС-21", "list_no": 101, "password": "secret123"},
        {"group_no": "!!!", "list_no": 5, "password": "secret123"},
        {"group_no": "", "list_no": 5, "password": "secret123"},
        {"list_no": 5, "password": "secret123"},
        {"group_no": "ИС-21", "list_no": 5},
    ]
    for payload in bad_payloads:
        response = client.post("/api/auth/register", json=payload)
        assert response.status_code == 422, f"{payload}: {response.status_code} {response.text}"


def test_invalid_login_payload_returns_422(client: TestClient) -> None:
    assert client.post("/api/auth/login", json={"login": "", "password": "x"}).status_code == 422
    assert (
        client.post("/api/auth/login", json={"login": "admin", "password": ""}).status_code == 422
    )
