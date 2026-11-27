"""Add durable idempotency records owned by AI Investigation Service.

Revision ID: 003
Revises: 002
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "investigation_idempotency_records",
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
            sa.Enum(
                "PROCESSING",
                "COMPLETED",
                "CONFLICT",
                name="investigation_idempotency_status",
            ),
            nullable=False,
            server_default="PROCESSING",
        ),
        sa.Column("result_reference", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("result_snapshot", postgresql.JSONB, nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "idempotency_key",
            "operation_type",
            name="uq_investigation_idempotency_key_operation_type",
        ),
    )
    op.create_index(
        "ix_investigation_idempotency_records_expires_at",
        "investigation_idempotency_records",
        ["expires_at"],
    )
    op.create_index(
        "ix_investigation_idempotency_key_operation",
        "investigation_idempotency_records",
        ["idempotency_key", "operation_type"],
    )


def downgrade() -> None:
    op.drop_table("investigation_idempotency_records")
    sa.Enum(name="investigation_idempotency_status").drop(op.get_bind(), checkfirst=True)