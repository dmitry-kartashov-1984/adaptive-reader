"""Выходной тест: проходы, 12 вопросов прохода и ответы с таймером.

Revision ID: 0003_final_testing
Revises: 0002_study_attempts
Create Date: 2026-05-27
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_final_testing"
down_revision: str | None = "0002_study_attempts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "final_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("chapter_id", sa.Integer(), nullable=False),
        sa.Column("run_no", sa.SmallInteger(), nullable=False),
        sa.Column("is_first", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timed_out", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("correct_count", sa.SmallInteger(), nullable=False),
        sa.Column("total_count", sa.SmallInteger(), nullable=False),
        sa.Column("correct_ratio", sa.Float(), nullable=True),
        sa.CheckConstraint("run_no >= 1", name="ck_final_runs_run_no_positive"),
        sa.CheckConstraint(
            "status IN ('in_progress', 'completed')", name="ck_final_runs_status"
        ),
        sa.CheckConstraint("correct_count >= 0", name="ck_final_runs_correct_nonnegative"),
        sa.CheckConstraint("correct_count <= total_count", name="ck_final_runs_correct_le_total"),
        sa.CheckConstraint(
            "correct_ratio IS NULL OR (correct_ratio >= 0 AND correct_ratio <= 1)",
            name="ck_final_runs_ratio_range",
        ),
        sa.ForeignKeyConstraint(
            ["chapter_id"],
            ["chapters.id"],
            name="fk_final_runs_chapter_id_chapters",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_final_runs_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_final_runs"),
        sa.UniqueConstraint(
            "user_id", "chapter_id", "run_no", name="uq_final_runs_user_chapter_run"
        ),
    )
    op.create_index(
        "uq_final_runs_one_first",
        "final_runs",
        ["user_id", "chapter_id"],
        unique=True,
        postgresql_where=sa.text("is_first"),
        sqlite_where=sa.text("is_first"),
    )
    op.create_index(
        "ix_final_runs_user_chapter_started",
        "final_runs",
        ["user_id", "chapter_id", "started_at"],
        unique=False,
    )

    op.create_table(
        "final_questions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("final_run_id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("base_question_id", sa.Integer(), nullable=True),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("is_replacement", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.CheckConstraint(
            "position >= 1 AND position <= 12", name="ck_final_questions_position_1_12"
        ),
        sa.ForeignKeyConstraint(
            ["base_question_id"],
            ["questions.id"],
            name="fk_final_questions_base_question_id_questions",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["final_run_id"],
            ["final_runs.id"],
            name="fk_final_questions_final_run_id_final_runs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["question_id"],
            ["questions.id"],
            name="fk_final_questions_question_id_questions",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_final_questions"),
        sa.UniqueConstraint(
            "final_run_id", "position", name="uq_final_questions_run_position"
        ),
        sa.UniqueConstraint(
            "final_run_id", "question_id", name="uq_final_questions_run_question"
        ),
    )
    op.create_index(
        "ix_final_questions_question_id", "final_questions", ["question_id"], unique=False
    )
    op.create_index(
        "ix_final_questions_base_question_id",
        "final_questions",
        ["base_question_id"],
        unique=False,
    )

    op.create_table(
        "final_answers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("final_run_id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("given_answer", sa.Text(), nullable=False),
        sa.Column("is_correct", sa.Boolean(), nullable=False),
        sa.Column(
            "answered_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["final_run_id"],
            ["final_runs.id"],
            name="fk_final_answers_final_run_id_final_runs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["question_id"],
            ["questions.id"],
            name="fk_final_answers_question_id_questions",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_final_answers"),
        sa.UniqueConstraint(
            "final_run_id", "question_id", name="uq_final_answers_run_question"
        ),
    )
    op.create_index("ix_final_answers_question_id", "final_answers", ["question_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_final_answers_question_id", table_name="final_answers")
    op.drop_table("final_answers")
    op.drop_index("ix_final_questions_base_question_id", table_name="final_questions")
    op.drop_index("ix_final_questions_question_id", table_name="final_questions")
    op.drop_table("final_questions")
    op.drop_index("ix_final_runs_user_chapter_started", table_name="final_runs")
    op.drop_index("uq_final_runs_one_first", table_name="final_runs")
    op.drop_table("final_runs")
