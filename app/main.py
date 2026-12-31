"""Точка входа FastAPI-приложения Adaptive Reader."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import get_settings
from .database import ensure_sqlite_dir, get_session_factory
from .errors import DomainError
from .routers import admin, analytics, auth, chapters, final, observability, pages, study
from .services.metrics import record_http_request
from .services.observability import (
    record_request_in_new_session,
    render_metrics,
    should_record_request,
)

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

    @application.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        path = request.url.path
        if not should_record_request(path):
            return await call_next(request)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            duration = time.perf_counter() - started
            route = request.scope.get("route")
            route_path = getattr(route, "path", None) or path
            record_http_request(request.method, route_path, status_code, duration)
            record_request_in_new_session(status_code, duration * 1000.0)

    @application.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @application.get("/api/health", tags=["service"])
    def health() -> dict:
        return {"status": "ok", "version": __version__, "environment": settings.environment}

    @application.get("/metrics", include_in_schema=False)
    def metrics() -> PlainTextResponse:
        try:
            with get_session_factory()() as db:
                text = render_metrics(db)
        except Exception:  # noqa: BLE001 - /metrics не должен падать из-за БД
            text = render_metrics(None)
        return PlainTextResponse(
            text, media_type="text/plain; version=0.0.4; charset=utf-8"
        )

    application.include_router(auth.router)
    application.include_router(chapters.router)
    application.include_router(study.router)
    application.include_router(final.router)
    application.include_router(analytics.router)
    application.include_router(admin.router)
    application.include_router(observability.router)
    application.include_router(pages.router)
    return application


app = create_app()
