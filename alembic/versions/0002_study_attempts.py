"""Поэтапное тестирование: попытки по абзацам и ответы пользователя.

Revision ID: 0002_study_attempts
Revises: 0001_initial_content
Create Date: 2026-05-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_study_attempts"
down_revision: str | None = "0001_initial_content"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "block_attempts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("block_id", sa.Integer(), nullable=False),
        sa.Column("iteration", sa.SmallInteger(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("correct_count", sa.SmallInteger(), nullable=False),
        sa.Column("total_count", sa.SmallInteger(), nullable=False),
        sa.Column("correct_ratio", sa.Float(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("gave_up", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.CheckConstraint("iteration >= 1", name="ck_block_attempts_iteration_positive"),
        sa.CheckConstraint("total_count >= 0", name="ck_block_attempts_total_nonnegative"),
        sa.CheckConstraint("correct_count >= 0", name="ck_block_attempts_correct_nonnegative"),
        sa.CheckConstraint("correct_count <= total_count", name="ck_block_attempts_correct_le_total"),
        sa.CheckConstraint(
            "correct_ratio IS NULL OR (correct_ratio >= 0 AND correct_ratio <= 1)",
            name="ck_block_attempts_ratio_range",
        ),
        sa.ForeignKeyConstraint(
            ["block_id"], ["blocks.id"], name="fk_block_attempts_block_id_blocks", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_block_attempts_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_block_attempts"),
        sa.UniqueConstraint(
            "user_id", "block_id", "iteration", name="uq_block_attempts_user_block_iter"
        ),
    )
    op.create_index(
        "ix_block_attempts_user_completed",
        "block_attempts",
        ["user_id", "completed_at"],
        unique=False,
    )
    op.create_index("ix_block_attempts_block_id", "block_attempts", ["block_id"], unique=False)

    op.create_table(
        "block_answers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("block_attempt_id", sa.Integer(), nullable=False),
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
            ["block_attempt_id"],
            ["block_attempts.id"],
            name="fk_block_answers_block_attempt_id_block_attempts",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["question_id"],
            ["questions.id"],
            name="fk_block_answers_question_id_questions",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_block_answers"),
        sa.UniqueConstraint(
            "block_attempt_id", "question_id", name="uq_block_answers_attempt_question"
        ),
    )
    op.create_index(
        "ix_block_answers_question_correct",
        "block_answers",
        ["question_id", "is_correct"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_block_answers_question_correct", table_name="block_answers")
    op.drop_table("block_answers")
    op.drop_index("ix_block_attempts_block_id", table_name="block_attempts")
    op.drop_index("ix_block_attempts_user_completed", table_name="block_attempts")
    op.drop_table("block_attempts")
