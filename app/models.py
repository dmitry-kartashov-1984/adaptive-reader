"""ORM-модели предметной области.

Ограничения целостности (NOT NULL, UNIQUE, CHECK, внешние ключи, частичный
уникальный индекс) объявлены здесь и дублируются в миграциях Alembic.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base
from .timeutils import utcnow


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("login", name="uq_users_login"),
        UniqueConstraint("group_no", "list_no", name="uq_users_group_list"),
        CheckConstraint("list_no >= 1 AND list_no <= 100", name="ck_users_list_no_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(64), nullable=False)
    group_no: Mapped[str] = mapped_column(String(20), nullable=False)
    list_no: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class Chapter(Base):
    __tablename__ = "chapters"
    __table_args__ = (
        UniqueConstraint("title", name="uq_chapters_title"),
        Index("ix_chapters_published_id", "is_published", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_published: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )

    paragraphs: Mapped[list[Paragraph]] = relationship(
        back_populates="chapter",
        cascade="all, delete-orphan",
        order_by="Paragraph.position",
        lazy="selectin",
    )


class Paragraph(Base):
    __tablename__ = "paragraphs"
    __table_args__ = (
        UniqueConstraint("chapter_id", "position", name="uq_paragraphs_chapter_position"),
        CheckConstraint("position IN (1, 2)", name="ck_paragraphs_position_1_2"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    chapter_id: Mapped[int] = mapped_column(
        ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)

    chapter: Mapped[Chapter] = relationship(back_populates="paragraphs")
    blocks: Mapped[list[Block]] = relationship(
        back_populates="paragraph",
        cascade="all, delete-orphan",
        order_by="Block.position",
        lazy="selectin",
    )


class Block(Base):
    __tablename__ = "blocks"
    __table_args__ = (
        UniqueConstraint("paragraph_id", "position", name="uq_blocks_paragraph_position"),
        CheckConstraint("position >= 1", name="ck_blocks_position_positive"),
        CheckConstraint("difficulty >= 1", name="ck_blocks_difficulty_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    paragraph_id: Mapped[int] = mapped_column(
        ForeignKey("paragraphs.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    difficulty: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)

    paragraph: Mapped[Paragraph] = relationship(back_populates="blocks")
    questions: Mapped[list[Question]] = relationship(
        back_populates="block",
        cascade="all, delete-orphan",
        order_by="Question.position",
        lazy="selectin",
    )


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (
        UniqueConstraint("block_id", "position", name="uq_questions_block_position"),
        CheckConstraint("position >= 1", name="ck_questions_position_positive"),
        Index("ix_questions_semantic_group", "semantic_group"),
        Index("ix_questions_block_base", "block_id", "is_final_base"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    block_id: Mapped[int] = mapped_column(
        ForeignKey("blocks.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    semantic_group: Mapped[str] = mapped_column(String(80), nullable=False)
    is_final_base: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    block: Mapped[Block] = relationship(back_populates="questions")
    answer_key: Mapped[AnswerKey] = relationship(
        back_populates="question",
        cascade="all, delete-orphan",
        single_parent=True,
        uselist=False,
        lazy="selectin",
    )


class AnswerKey(Base):
    __tablename__ = "answer_keys"
    __table_args__ = (UniqueConstraint("question_id", name="uq_answer_keys_question_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), nullable=False
    )
    key_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    question: Mapped[Question] = relationship(back_populates="answer_key")


class BlockAttempt(Base):
    """Одна итерация теста по абзацу в рамках поэтапного прохождения."""

    __tablename__ = "block_attempts"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "block_id", "iteration", name="uq_block_attempts_user_block_iter"
        ),
        CheckConstraint("iteration >= 1", name="ck_block_attempts_iteration_positive"),
        CheckConstraint("total_count >= 0", name="ck_block_attempts_total_nonnegative"),
        CheckConstraint("correct_count >= 0", name="ck_block_attempts_correct_nonnegative"),
        CheckConstraint("correct_count <= total_count", name="ck_block_attempts_correct_le_total"),
        CheckConstraint(
            "correct_ratio IS NULL OR (correct_ratio >= 0 AND correct_ratio <= 1)",
            name="ck_block_attempts_ratio_range",
        ),
        Index("ix_block_attempts_user_completed", "user_id", "completed_at"),
        Index("ix_block_attempts_block_id", "block_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    block_id: Mapped[int] = mapped_column(
        ForeignKey("blocks.id", ondelete="CASCADE"), nullable=False
    )
    iteration: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    correct_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    total_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    correct_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    gave_up: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    answers: Mapped[list[BlockAnswer]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan", lazy="selectin"
    )


class BlockAnswer(Base):
    __tablename__ = "block_answers"
    __table_args__ = (
        UniqueConstraint(
            "block_attempt_id", "question_id", name="uq_block_answers_attempt_question"
        ),
        Index("ix_block_answers_question_correct", "question_id", "is_correct"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    block_attempt_id: Mapped[int] = mapped_column(
        ForeignKey("block_attempts.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"), nullable=False)
    given_answer: Mapped[str] = mapped_column(Text, nullable=False)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False)
    answered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    attempt: Mapped[BlockAttempt] = relationship(back_populates="answers")
    question: Mapped[Question] = relationship()


class FinalRun(Base):
    """Проход выходного теста по главе (12 вопросов)."""

    __tablename__ = "final_runs"
    __table_args__ = (
        UniqueConstraint("user_id", "chapter_id", "run_no", name="uq_final_runs_user_chapter_run"),
        Index(
            "uq_final_runs_one_first",
            "user_id",
            "chapter_id",
            unique=True,
            postgresql_where=text("is_first"),
            sqlite_where=text("is_first"),
        ),
        Index("ix_final_runs_user_chapter_started", "user_id", "chapter_id", "started_at"),
        CheckConstraint("run_no >= 1", name="ck_final_runs_run_no_positive"),
        CheckConstraint("status IN ('in_progress', 'completed')", name="ck_final_runs_status"),
        CheckConstraint("correct_count >= 0", name="ck_final_runs_correct_nonnegative"),
        CheckConstraint("correct_count <= total_count", name="ck_final_runs_correct_le_total"),
        CheckConstraint(
            "correct_ratio IS NULL OR (correct_ratio >= 0 AND correct_ratio <= 1)",
            name="ck_final_runs_ratio_range",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    chapter_id: Mapped[int] = mapped_column(
        ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False
    )
    run_no: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_first: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="in_progress")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    timed_out: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    correct_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    total_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    correct_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)

    questions: Mapped[list[FinalQuestion]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="FinalQuestion.position",
        lazy="selectin",
    )
    answers: Mapped[list[FinalAnswer]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class FinalQuestion(Base):
    __tablename__ = "final_questions"
    __table_args__ = (
        UniqueConstraint("final_run_id", "position", name="uq_final_questions_run_position"),
        UniqueConstraint("final_run_id", "question_id", name="uq_final_questions_run_question"),
        CheckConstraint(
            "position >= 1 AND position <= 12", name="ck_final_questions_position_1_12"
        ),
        Index("ix_final_questions_question_id", "question_id"),
        Index("ix_final_questions_base_question_id", "base_question_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    final_run_id: Mapped[int] = mapped_column(
        ForeignKey("final_runs.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"), nullable=False)
    base_question_id: Mapped[int | None] = mapped_column(
        ForeignKey("questions.id", ondelete="SET NULL"), nullable=True
    )
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_replacement: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    run: Mapped[FinalRun] = relationship(back_populates="questions")
    question: Mapped[Question] = relationship(foreign_keys=[question_id])
    base_question: Mapped[Question | None] = relationship(foreign_keys=[base_question_id])


class FinalAnswer(Base):
    __tablename__ = "final_answers"
    __table_args__ = (
        UniqueConstraint("final_run_id", "question_id", name="uq_final_answers_run_question"),
        Index("ix_final_answers_question_id", "question_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    final_run_id: Mapped[int] = mapped_column(
        ForeignKey("final_runs.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"), nullable=False)
    given_answer: Mapped[str] = mapped_column(Text, nullable=False)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False)
    answered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    run: Mapped[FinalRun] = relationship(back_populates="answers")
    question: Mapped[Question] = relationship()
