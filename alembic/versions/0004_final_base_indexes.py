"""Признак базового вопроса выходного теста и индексы выборок списков/вопросов.

Revision ID: 0004_final_base_indexes
Revises: 0003_final_testing
Create Date: 2026-06-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_final_base_indexes"
down_revision: str | None = "0003_final_testing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "questions",
        sa.Column(
            "is_final_base",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_questions_block_base", "questions", ["block_id", "is_final_base"], unique=False
    )
    op.create_index(
        "ix_chapters_published_id", "chapters", ["is_published", "id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_chapters_published_id", table_name="chapters")
    op.drop_index("ix_questions_block_base", table_name="questions")
    with op.batch_alter_table("questions") as batch_op:
        batch_op.drop_column("is_final_base")
