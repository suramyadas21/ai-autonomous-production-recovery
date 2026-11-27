"""Persist AI Investigation provider attempts and terminal failures.

Revision ID: 004
Revises: 003
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # PostgreSQL enum additions are intentionally retained on downgrade because
    # removing an enum value requires rebuilding the type and dependent column.
    op.execute(
        "ALTER TYPE investigation_idempotency_status ADD VALUE IF NOT EXISTS 'FAILED'"
    )
    op.add_column(
        "investigation_idempotency_records",
        sa.Column("attempt_reference", postgresql.UUID(as_uuid=True), nullable=True),
    )

    attempt_status = postgresql.ENUM(
        "PROCESSING", "SUCCEEDED", "FAILED", name="investigation_attempt_status"
    )
    failure_category = postgresql.ENUM(
        "INVALID_RESPONSE",
        "PROVIDER_TIMEOUT",
        "PROVIDER_UNAVAILABLE",
        "PROVIDER_ERROR",
        name="investigation_failure_category",
    )
    bind = op.get_bind()
    attempt_status.create(bind, checkfirst=True)
    failure_category.create(bind, checkfirst=True)

    op.create_table(
        "investigation_attempts",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "incident_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id"),
            nullable=False,
        ),
        sa.Column(
            "idempotency_record_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("investigation_idempotency_records.id"),
            nullable=True,
        ),
        sa.Column("status", attempt_status, nullable=False, server_default="PROCESSING"),
        sa.Column("provider_name", sa.String(100), nullable=True),
        sa.Column("model_name", sa.String(100), nullable=True),
        sa.Column("prompt_version", sa.String(50), nullable=True),
        sa.Column(
            "investigation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("investigations.id"),
            nullable=True,
            unique=True,
        ),
        sa.Column("failure_category", failure_category, nullable=True),
        sa.Column("failure_message", sa.String(160), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_investigation_attempts_incident_id", "investigation_attempts", ["incident_id"])
    op.create_index(
        "ix_investigation_attempts_idempotency_record_id",
        "investigation_attempts",
        ["idempotency_record_id"],
    )


def downgrade() -> None:
    op.drop_table("investigation_attempts")
    op.drop_column("investigation_idempotency_records", "attempt_reference")
    op.alter_column(
        "investigation_idempotency_records", "execution_status", server_default=None
    )
    op.execute("ALTER TYPE investigation_idempotency_status RENAME TO investigation_idempotency_status_004")
    replacement = postgresql.ENUM(
        "PROCESSING", "COMPLETED", "CONFLICT", name="investigation_idempotency_status"
    )
    replacement.create(op.get_bind(), checkfirst=True)
    op.execute(
        "ALTER TABLE investigation_idempotency_records "
        "ALTER COLUMN execution_status TYPE investigation_idempotency_status "
        "USING execution_status::text::investigation_idempotency_status"
    )
    op.execute(
        "ALTER TABLE investigation_idempotency_records "
        "ALTER COLUMN execution_status SET DEFAULT 'PROCESSING'"
    )
    op.execute("DROP TYPE investigation_idempotency_status_004")
    postgresql.ENUM(name="investigation_attempt_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="investigation_failure_category").drop(op.get_bind(), checkfirst=True)
