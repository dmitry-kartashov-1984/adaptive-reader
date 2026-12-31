"""Точка входа FastAPI-приложения Adaptive Reader."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import get_settings
from .database import ensure_sqlite_dir
from .errors import DomainError
from .routers import admin, analytics, auth, chapters, final, pages, study

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app() -> FastAPI:
    settings = get_settings()
    ensure_sqlite_dir(settings.database_url)

    application = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=(
            "Адаптивное чтение главы с поэтапным тестированием по абзацам, "
            "выходным тестом из 12 вопросов, таймером 15 минут, аналитикой и админ-модулем."
        ),
    )
    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @application.get("/api/health", tags=["service"])
    def health() -> dict:
        return {"status": "ok", "version": __version__, "environment": settings.environment}

    application.include_router(auth.router)
    application.include_router(chapters.router)
    application.include_router(study.router)
    application.include_router(final.router)
    application.include_router(analytics.router)
    application.include_router(admin.router)
    application.include_router(pages.router)
    return application


app = create_app()
