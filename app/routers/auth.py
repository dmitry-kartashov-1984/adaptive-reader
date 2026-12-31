"""Регистрация, вход, выход и текущий пользователь."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError

from ..config import get_settings
from ..dependencies import CurrentUser, DbSession
from ..errors import DomainError
from ..models import User
from ..schemas import LoginRequest, RegisterRequest, TokenResponse, UserOut
from ..security import generate_login, hash_secret, make_session_token, verify_secret
from ..services.metrics import registry

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        max_age=settings.session_max_age_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def _token_response(response: Response, user: User) -> TokenResponse:
    settings = get_settings()
    token = make_session_token(user.id, settings)
    _set_session_cookie(response, token)
    return TokenResponse(access_token=token, user=UserOut.model_validate(user))


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register_user(
    payload: RegisterRequest,
    response: Response,
    db: DbSession,
) -> TokenResponse:
    settings = get_settings()
    login = generate_login(payload.group_no, payload.list_no)
    existing = db.scalars(
        select(User).where(
            or_(
                User.login == login,
                and_(User.group_no == payload.group_no, User.list_no == payload.list_no),
            )
        )
    ).first()
    if existing is not None:
        raise DomainError(
            409,
            "Пользователь с такими номером группы и номером в списке уже зарегистрирован",
        )

    user = User(
        login=login,
        group_no=payload.group_no,
        list_no=payload.list_no,
        password_hash=hash_secret(payload.password, settings.hash_iterations),
        is_admin=False,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DomainError(
            409, "Пользователь с такими номером группы и номером в списке уже зарегистрирован"
        ) from exc
    except Exception:
        db.rollback()
        raise
    db.refresh(user)
    registry.inc("adaptive_reading_users_registered_total")
    return _token_response(response, user)


@router.post("/login", response_model=TokenResponse)
def login_user(payload: LoginRequest, response: Response, db: DbSession) -> TokenResponse:
    user = db.scalars(select(User).where(User.login == payload.login)).first()
    if user is None or not verify_secret(payload.password, user.password_hash):
        raise DomainError(401, "Неверный логин или пароль")
    return _token_response(response, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def logout_user() -> Response:
    settings = get_settings()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(key=settings.cookie_name, path="/", samesite="lax")
    return response


@router.get("/me", response_model=UserOut)
def read_me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


# Совместимый импорт для аннотаций зависимостей в других модулях.
AuthDependency = Annotated[User, Depends(CurrentUser)]  # type: ignore[valid-type]
