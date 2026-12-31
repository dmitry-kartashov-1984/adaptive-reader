"""HTML-страницы приложения (тонкие оболочки, данные загружаются через REST API)."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from ..config import get_settings
from ..dependencies import resolve_user
from ..errors import DomainError
from ..models import User
from ..services.content import get_chapter_for_read

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter(include_in_schema=False)


def _redirect_to_login(request: Request) -> RedirectResponse:
    target = quote(request.url.path, safe="/")
    return RedirectResponse(url=f"/login?next={target}", status_code=303)


def _render(request: Request, name: str, user: User | None, **context) -> HTMLResponse:
    return templates.TemplateResponse(request=request, name=name, context={"user": user, **context})


@router.get("/", response_class=HTMLResponse)
def index(request: Request, db=None):  # type: ignore[no-untyped-def]
    from ..database import get_session_factory

    with get_session_factory()() as session:
        user = resolve_user(request, session)
    return RedirectResponse("/library" if user else "/login", status_code=303)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    from ..database import get_session_factory

    with get_session_factory()() as session:
        user = resolve_user(request, session)
    if user:
        return RedirectResponse("/library", status_code=303)
    return _render(request, "login.html", None)


@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request):
    from ..database import get_session_factory

    with get_session_factory()() as session:
        user = resolve_user(request, session)
    if user:
        return RedirectResponse("/library", status_code=303)
    return _render(request, "register.html", None)


@router.get("/library", response_class=HTMLResponse)
def library_page(request: Request):
    from ..database import get_session_factory

    with get_session_factory()() as session:
        user = resolve_user(request, session)
    if user is None:
        return _redirect_to_login(request)
    return _render(request, "library.html", user, active="library")


@router.get("/chapters/{chapter_id}", response_class=HTMLResponse)
def chapter_page(chapter_id: int, request: Request):
    from ..database import get_session_factory

    with get_session_factory()() as session:
        user = resolve_user(request, session)
        if user is None:
            return _redirect_to_login(request)
        try:
            chapter = get_chapter_for_read(session, chapter_id, include_unpublished=user.is_admin)
        except DomainError:
            return _render(request, "404.html", user, message="Глава не найдена")
    return _render(
        request,
        "chapter.html",
        user,
        active="library",
        chapter_id=chapter.id,
        chapter_title=chapter.title,
    )


@router.get("/chapters/{chapter_id}/paragraphs/{position}", response_class=HTMLResponse)
def paragraph_test_page(chapter_id: int, position: int, request: Request):
    from ..database import get_session_factory

    with get_session_factory()() as session:
        user = resolve_user(request, session)
        if user is None:
            return _redirect_to_login(request)
        try:
            chapter = get_chapter_for_read(session, chapter_id, include_unpublished=user.is_admin)
        except DomainError:
            return _render(request, "404.html", user, message="Глава не найдена")
        paragraph = next((item for item in chapter.paragraphs if item.position == position), None)
        if paragraph is None:
            return _render(request, "404.html", user, message="Параграф не найден")
    return _render(
        request,
        "paragraph_test.html",
        user,
        active="library",
        chapter_id=chapter.id,
        chapter_title=chapter.title,
        paragraph_id=paragraph.id,
        paragraph_position=paragraph.position,
    )


@router.get("/chapters/{chapter_id}/final", response_class=HTMLResponse)
def final_test_page(chapter_id: int, request: Request):
    from ..database import get_session_factory

    with get_session_factory()() as session:
        user = resolve_user(request, session)
        if user is None:
            return _redirect_to_login(request)
        try:
            chapter = get_chapter_for_read(session, chapter_id, include_unpublished=user.is_admin)
        except DomainError:
            return _render(request, "404.html", user, message="Глава не найдена")
    return _render(
        request,
        "final_test.html",
        user,
        active="library",
        chapter_id=chapter.id,
        chapter_title=chapter.title,
    )


@router.get("/chapters/{chapter_id}/analytics", response_class=HTMLResponse)
def analytics_page(chapter_id: int, request: Request):
    from ..database import get_session_factory

    with get_session_factory()() as session:
        user = resolve_user(request, session)
        if user is None:
            return _redirect_to_login(request)
        try:
            chapter = get_chapter_for_read(session, chapter_id, include_unpublished=user.is_admin)
        except DomainError:
            return _render(request, "404.html", user, message="Глава не найдена")
    return _render(
        request,
        "analytics.html",
        user,
        active="library",
        chapter_id=chapter.id,
        chapter_title=chapter.title,
    )


@router.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request):
    from ..database import get_session_factory

    with get_session_factory()() as session:
        user = resolve_user(request, session)
    if user is None:
        return _redirect_to_login(request)
    if not user.is_admin:
        return _render(
            request,
            "403.html",
            user,
            message="Раздел доступен только администратору",
        )
    return _render(request, "admin.html", user, active="admin")


@router.get("/observability", response_class=HTMLResponse)
def observability_page(request: Request):
    from ..database import get_session_factory

    with get_session_factory()() as session:
        user = resolve_user(request, session)
    if user is None:
        return _redirect_to_login(request)
    if not user.is_admin:
        return _render(
            request,
            "403.html",
            user,
            message="Раздел доступен только администратору",
        )
    return _render(request, "observability.html", user, active="observability")


__all__ = ["router", "get_settings"]
