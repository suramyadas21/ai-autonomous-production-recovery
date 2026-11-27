"""Add Patch and Validation-owned patch-generation idempotency records.

Revision ID: 007
Revises: 006
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "007"
down_revision: Union[str, None] = "006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    status_type = postgresql.ENUM(
        "PROCESSING",
        "COMPLETED",
        "FAILED",
        name="patch_generation_idempotency_status",
    )
    status_type.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "patch_generation_idempotency_records",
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
            status_type,
            nullable=False,
            server_default="PROCESSING",
        ),
        sa.Column(
            "result_reference",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("patch_proposals.id"),
            nullable=True,
        ),
        sa.Column(
            "attempt_reference",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("patch_proposals.id"),
            nullable=True,
        ),
        sa.Column("result_snapshot", sa.JSON(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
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
            name="uq_patch_generation_idempotency_key_operation_type",
        ),
    )
    op.create_index(
        "ix_patch_generation_idempotency_records_expires_at",
        "patch_generation_idempotency_records",
        ["expires_at"],
    )
    op.create_index(
        "ix_patch_generation_idempotency_key_operation",
        "patch_generation_idempotency_records",
        ["idempotency_key", "operation_type"],
    )


def downgrade() -> None:
    op.drop_table("patch_generation_idempotency_records")
    postgresql.ENUM(
        name="patch_generation_idempotency_status"
    ).drop(op.get_bind(), checkfirst=True)
