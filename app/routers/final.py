"""Выходной тест: старт/продолжение, состояние и отправка ответов."""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from ..dependencies import CurrentUser, DbSession
from ..schemas import FinalResultOut, FinalRunStateOut, FinalStartOut, FinalSubmitRequest
from ..services.final import get_final_run_state, start_final_run, submit_final_run

router = APIRouter(prefix="/api", tags=["final-test"])


@router.post("/chapters/{chapter_id}/final/start", response_model=FinalStartOut)
def start_final(
    chapter_id: int,
    response: Response,
    user: CurrentUser,
    db: DbSession,
) -> dict:
    result = start_final_run(db, user, chapter_id)
    response.status_code = status.HTTP_200_OK if result["resumed"] else status.HTTP_201_CREATED
    return result


@router.get("/final-runs/{run_id}", response_model=FinalRunStateOut)
def read_final_run(run_id: int, user: CurrentUser, db: DbSession) -> dict:
    return get_final_run_state(db, user, run_id)


@router.post("/final-runs/{run_id}/submit", response_model=FinalResultOut)
def submit_final(
    run_id: int,
    payload: FinalSubmitRequest,
    user: CurrentUser,
    db: DbSession,
) -> dict:
    return submit_final_run(db, user, run_id, payload.answers)
