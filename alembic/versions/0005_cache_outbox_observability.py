"""Кеш, transactional outbox, доставки уведомлений и минутные SLI-бакеты.

Revision ID: 0005_cache_outbox_observability
Revises: 0004_final_base_indexes
Create Date: 2026-06-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_cache_outbox_observability"
down_revision: str | None = "0004_final_base_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "content_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_content_state"),
    )
    op.execute(sa.text("INSERT INTO content_state (id, version) VALUES (1, 1)"))

    op.create_table(
        "outbox_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("aggregate_type", sa.String(length=64), nullable=True),
        sa.Column("aggregate_id", sa.Integer(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column(
            "state",
            sa.String(length=16),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default=sa.text("5"), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('pending', 'processing', 'delivered', 'dlq')",
            name="ck_outbox_events_state",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_outbox_events_attempts_nonnegative"),
        sa.CheckConstraint("max_attempts >= 1", name="ck_outbox_events_max_attempts_positive"),
        sa.PrimaryKeyConstraint("id", name="pk_outbox_events"),
        sa.UniqueConstraint("idempotency_key", name="uq_outbox_events_idempotency_key"),
    )
    op.create_index(
        "ix_outbox_events_state_next_attempt",
        "outbox_events",
        ["state", "next_attempt_at"],
        unique=False,
    )
    op.create_index(
        "ix_outbox_events_state_lease",
        "outbox_events",
        ["state", "lease_expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_outbox_events_aggregate",
        "outbox_events",
        ["aggregate_type", "aggregate_id"],
        unique=False,
    )

    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("outbox_event_id", sa.Integer(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("recipient", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("message_id", sa.String(length=64), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("attempt >= 1", name="ck_notification_deliveries_attempt_positive"),
        sa.CheckConstraint(
            "status IN ('sent', 'failed')", name="ck_notification_deliveries_status"
        ),
        sa.ForeignKeyConstraint(
            ["outbox_event_id"],
            ["outbox_events.id"],
            name="fk_notification_deliveries_outbox_event_id_outbox_events",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notification_deliveries"),
    )
    op.create_index(
        "uq_notification_deliveries_sent_event",
        "notification_deliveries",
        ["outbox_event_id"],
        unique=True,
        postgresql_where=sa.text("status = 'sent'"),
        sqlite_where=sa.text("status = 'sent'"),
    )
    op.create_index(
        "ix_notification_deliveries_event_id",
        "notification_deliveries",
        ["outbox_event_id"],
        unique=False,
    )
    op.create_index(
        "ix_notification_deliveries_delivered_at",
        "notification_deliveries",
        ["delivered_at"],
        unique=False,
    )

    op.create_table(
        "sli_minute_buckets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("bucket_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requests_total", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("errors_5xx", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "client_errors_4xx", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "latency_le_100_ms", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "latency_le_300_ms", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "latency_le_1000_ms", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "latency_gt_1000_ms", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.CheckConstraint(
            "client_errors_4xx >= 0", name="ck_sli_minute_buckets_client_errors_nonnegative"
        ),
        sa.CheckConstraint("errors_5xx >= 0", name="ck_sli_minute_buckets_errors_nonnegative"),
        sa.CheckConstraint(
            "latency_le_100_ms >= 0", name="ck_sli_minute_buckets_le100_nonnegative"
        ),
        sa.CheckConstraint(
            "latency_le_300_ms >= 0", name="ck_sli_minute_buckets_le300_nonnegative"
        ),
        sa.CheckConstraint(
            "latency_le_1000_ms >= 0", name="ck_sli_minute_buckets_le1000_nonnegative"
        ),
        sa.CheckConstraint(
            "latency_gt_1000_ms >= 0", name="ck_sli_minute_buckets_gt1000_nonnegative"
        ),
        sa.CheckConstraint(
            "requests_total >= 0", name="ck_sli_minute_buckets_requests_nonnegative"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_sli_minute_buckets"),
        sa.UniqueConstraint("bucket_start", name="uq_sli_minute_buckets_bucket_start"),
    )


def downgrade() -> None:
    op.drop_table("sli_minute_buckets")
    op.drop_index(
        "ix_notification_deliveries_delivered_at", table_name="notification_deliveries"
    )
    op.drop_index("ix_notification_deliveries_event_id", table_name="notification_deliveries")
    op.drop_index(
        "uq_notification_deliveries_sent_event",
        table_name="notification_deliveries",
        postgresql_where=sa.text("status = 'sent'"),
        sqlite_where=sa.text("status = 'sent'"),
    )
    op.drop_table("notification_deliveries")
    op.drop_index("ix_outbox_events_aggregate", table_name="outbox_events")
    op.drop_index("ix_outbox_events_state_lease", table_name="outbox_events")
    op.drop_index("ix_outbox_events_state_next_attempt", table_name="outbox_events")
    op.drop_table("outbox_events")
    op.drop_table("content_state")
