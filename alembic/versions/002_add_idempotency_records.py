"""Add idempotency_records table.

Revision ID: 002
Revises: 001
Create Date: 2026-11-14

Adds the IdempotencyRecord entity owned by the Core API.
Enforces a unique constraint on (idempotency_key, operation_type) to
prevent concurrent duplicate inserts.

See architecture-design.md §5.2, §5.4, §7.5, §13.4.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── Core API: idempotency records ────────────────────────────────────
    op.create_table(
        "idempotency_records",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("idempotency_key", sa.String(512), nullable=False),
        sa.Column("operation_type", sa.String(100), nullable=False),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column(
            "execution_status",
            sa.String(50),
            nullable=False,
            server_default="PROCESSING",
        ),
        sa.Column(
            "result_reference",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column("result_snapshot", postgresql.JSONB, nullable=True),
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "idempotency_key",
            "operation_type",
            name="uq_idempotency_key_operation_type",
        ),
    )
    op.create_index(
        "ix_idempotency_records_expires_at",
        "idempotency_records",
        ["expires_at"],
    )
    op.create_index(
        "ix_idempotency_records_key_op",
        "idempotency_records",
        ["idempotency_key", "operation_type"],
    )


def downgrade() -> None:
    op.drop_table("idempotency_records")
