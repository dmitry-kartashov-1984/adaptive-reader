"""Pydantic-схемы запросов и ответов REST API."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .security import is_valid_login_group, normalize_answer, normalize_login_group

SEMANTIC_GROUP_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁё_-]{2,80}")


def _strip_required(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("Поле не может быть пустым")
    return stripped


# ---------------------------------------------------------------------------
# Авторизация и пользователи
# ---------------------------------------------------------------------------


class RegisterRequest(BaseModel):
    group_no: str = Field(min_length=1, max_length=20)
    list_no: int = Field(ge=1, le=100)
    password: str = Field(min_length=6, max_length=128)

    @field_validator("group_no")
    @classmethod
    def validate_group_no(cls, value: str) -> str:
        normalized = normalize_login_group(value)
        if not is_valid_login_group(normalized):
            raise ValueError("Номер группы: 1–20 символов (буквы, цифры, дефис, подчёркивание)")
        return normalized


class LoginRequest(BaseModel):
    login: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("login")
    @classmethod
    def clean_login(cls, value: str) -> str:
        return value.strip()


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    login: str
    group_no: str
    list_no: int
    is_admin: bool


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------------------------------------------------------------------------
# Главы и контент
# ---------------------------------------------------------------------------


class ChapterCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    is_published: bool = True

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        return _strip_required(value)


class ChapterUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    is_published: bool | None = None

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str | None) -> str | None:
        return _strip_required(value) if value is not None else None


class ChapterListItem(BaseModel):
    id: int
    title: str
    description: str
    is_published: bool
    paragraph_count: int
    block_count: int
    question_count: int


class ChapterListOut(BaseModel):
    items: list[ChapterListItem]
    total: int
    page: int
    size: int
    pages: int


class ParagraphCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    position: int | None = Field(default=None, ge=1, le=2)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        return _strip_required(value)


class ParagraphUpdate(BaseModel):
    title: str = Field(min_length=2, max_length=200)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        return _strip_required(value)


class BlockCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    text: str = Field(min_length=10, max_length=10000)
    difficulty: int | None = Field(default=None, ge=1, le=50)

    @field_validator("title", "text")
    @classmethod
    def clean_text(cls, value: str) -> str:
        return _strip_required(value)


class BlockUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    text: str | None = Field(default=None, min_length=10, max_length=10000)

    @field_validator("title", "text")
    @classmethod
    def clean_text(cls, value: str | None) -> str | None:
        return _strip_required(value) if value is not None else None


class QuestionCreate(BaseModel):
    text: str = Field(min_length=3, max_length=2000)
    answer_key: str = Field(min_length=1, max_length=200)
    semantic_group: str = Field(min_length=2, max_length=80)
    is_final_base: bool = False

    @field_validator("text", "answer_key")
    @classmethod
    def clean_required(cls, value: str) -> str:
        return _strip_required(value)

    @field_validator("semantic_group")
    @classmethod
    def clean_semantic_group(cls, value: str) -> str:
        stripped = value.strip()
        if not SEMANTIC_GROUP_RE.fullmatch(stripped):
            raise ValueError("semantic_group: 2–80 символов (буквы, цифры, _, -)")
        return stripped

    @field_validator("answer_key")
    @classmethod
    def key_not_empty_after_normalization(cls, value: str) -> str:
        if not normalize_answer(value):
            raise ValueError("Ключ ответа пуст после нормализации")
        return value.strip()


class QuestionUpdate(BaseModel):
    text: str | None = Field(default=None, min_length=3, max_length=2000)
    answer_key: str | None = Field(default=None, min_length=1, max_length=200)
    semantic_group: str | None = Field(default=None, min_length=2, max_length=80)
    is_final_base: bool | None = None

    @field_validator("text", "answer_key")
    @classmethod
    def clean_required(cls, value: str | None) -> str | None:
        return _strip_required(value) if value is not None else None

    @field_validator("semantic_group")
    @classmethod
    def clean_semantic_group(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not SEMANTIC_GROUP_RE.fullmatch(stripped):
            raise ValueError("semantic_group: 2–80 символов (буквы, цифры, _, -)")
        return stripped

    @field_validator("answer_key")
    @classmethod
    def key_not_empty_after_normalization(cls, value: str | None) -> str | None:
        if value is not None and not normalize_answer(value):
            raise ValueError("Ключ ответа пуст после нормализации")
        return value


# ---------------------------------------------------------------------------
# Чтение главы, тесты и аналитика
# ---------------------------------------------------------------------------


class BlockReadingOut(BaseModel):
    id: int
    position: int
    difficulty: int
    title: str
    text: str
    question_count: int


class ParagraphReadingOut(BaseModel):
    id: int
    position: int
    title: str
    blocks: list[BlockReadingOut]


class ChapterReadingOut(BaseModel):
    id: int
    title: str
    description: str
    is_published: bool
    paragraphs: list[ParagraphReadingOut]


class QuestionPublicOut(BaseModel):
    id: int
    position: int
    text: str


class QuestionAdminOut(BaseModel):
    id: int
    block_id: int
    position: int
    text: str
    semantic_group: str
    is_final_base: bool
    has_key: bool


class BlockAdminOut(BaseModel):
    id: int
    paragraph_id: int
    position: int
    difficulty: int
    title: str
    text: str
    questions: list[QuestionAdminOut]


class ParagraphAdminOut(BaseModel):
    id: int
    chapter_id: int
    position: int
    title: str
    blocks: list[BlockAdminOut]


class ChapterStructureOut(BaseModel):
    id: int
    title: str
    description: str
    is_published: bool
    paragraphs: list[ParagraphAdminOut]


class AnswerIn(BaseModel):
    question_id: int = Field(ge=1)
    answer: str = Field(default="", max_length=1000)

    @field_validator("answer")
    @classmethod
    def strip_answer(cls, value: str) -> str:
        return value.strip()


class BlockAttemptCreate(BaseModel):
    answers: list[AnswerIn] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_questions(self) -> Self:
        ids = [answer.question_id for answer in self.answers]
        if len(ids) != len(set(ids)):
            raise ValueError("Вопрос не должен встречаться в ответах дважды")
        return self


class FinalSubmitRequest(BaseModel):
    answers: list[AnswerIn] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def unique_questions(self) -> Self:
        ids = [answer.question_id for answer in self.answers]
        if len(ids) != len(set(ids)):
            raise ValueError("Вопрос не должен встречаться в ответах дважды")
        return self


class BlockTestOut(BaseModel):
    id: int
    position: int
    difficulty: int
    title: str
    text: str
    iteration: int
    questions: list[QuestionPublicOut]


class ParagraphTestOut(BaseModel):
    paragraph_id: int
    paragraph_position: int
    paragraph_title: str
    chapter_id: int
    completed: bool
    blocks: list[BlockTestOut]


class AttemptResultOut(BaseModel):
    block_id: int
    iteration: int
    correct_count: int
    total_count: int
    correct_ratio: float
    threshold: float
    passed: bool
    gave_up: bool
    repeated_required: bool
    paragraph_completed: bool
    next_paragraph_id: int | None


class IterationOut(BaseModel):
    iteration: int
    correct_count: int
    total_count: int
    correct_ratio: float
    passed: bool
    gave_up: bool
    completed_at: datetime
    color: dict[str, str]


class BlockProgressOut(BaseModel):
    block_id: int
    position: int
    difficulty: int
    title: str
    attempts_count: int
    status: str
    last_ratio: float | None
    iterations: list[IterationOut]


class ParagraphProgressOut(BaseModel):
    paragraph_id: int
    position: int
    title: str
    unlocked: bool
    completed: bool
    blocks: list[BlockProgressOut]


class FinalRunSummaryOut(BaseModel):
    run_id: int
    run_no: int
    is_first: bool
    status: str
    started_at: datetime
    completed_at: datetime | None
    deadline_at: datetime | None
    timed_out: bool
    correct_count: int
    total_count: int
    correct_ratio: float | None


class ChapterProgressOut(BaseModel):
    chapter_id: int
    paragraphs: list[ParagraphProgressOut]
    chapter_completed: bool
    final_ready: bool
    final_blocked_reason: str | None
    final_runs: list[FinalRunSummaryOut]
    active_final_run_id: int | None
    threshold: float


class FinalQuestionStartOut(BaseModel):
    question_id: int
    position: int
    text: str


class FinalStartOut(BaseModel):
    run_id: int
    run_no: int
    is_first: bool
    resumed: bool
    started_at: datetime
    deadline_at: datetime | None
    remaining_seconds: int | None
    questions: list[FinalQuestionStartOut]


class FinalResultOut(BaseModel):
    run_id: int
    run_no: int
    status: str
    timed_out: bool
    correct_count: int
    total_count: int
    correct_ratio: float
    started_at: datetime
    completed_at: datetime
    deadline_at: datetime | None


class FinalRunStateOut(BaseModel):
    run_id: int
    run_no: int
    is_first: bool
    status: str
    started_at: datetime
    deadline_at: datetime | None
    remaining_seconds: int | None
    questions: list[FinalQuestionStartOut] | None
    result: FinalResultOut | None
