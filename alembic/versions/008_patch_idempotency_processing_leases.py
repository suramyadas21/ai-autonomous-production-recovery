"""Separate patch-processing leases from terminal result retention.

Revision ID: 008
Revises: 007
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index(
        "ix_patch_generation_idempotency_records_expires_at",
        table_name="patch_generation_idempotency_records",
    )
    op.alter_column(
        "patch_generation_idempotency_records",
        "expires_at",
        new_column_name="result_expires_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=True,
    )
    op.add_column(
        "patch_generation_idempotency_records",
        sa.Column("claim_token", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.execute(
        "UPDATE patch_generation_idempotency_records "
        "SET claim_token = gen_random_uuid() WHERE claim_token IS NULL"
    )
    op.alter_column(
        "patch_generation_idempotency_records",
        "claim_token",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
        server_default=sa.text("gen_random_uuid()"),
    )
    op.add_column(
        "patch_generation_idempotency_records",
        sa.Column("processing_lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Legacy PROCESSING claims have no trustworthy lease. Keep them locked for
    # explicit reconciliation rather than guessing that their workers stopped.
    op.execute(
        "UPDATE patch_generation_idempotency_records "
        "SET result_expires_at = NULL WHERE execution_status = 'PROCESSING'"
    )
    op.create_index(
        "ix_patch_generation_idempotency_records_result_expires_at",
        "patch_generation_idempotency_records",
        ["result_expires_at"],
    )
    op.create_index(
        "ix_patch_generation_idempotency_records_processing_lease_expires_at",
        "patch_generation_idempotency_records",
        ["processing_lease_expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_patch_generation_idempotency_records_processing_lease_expires_at",
        table_name="patch_generation_idempotency_records",
    )
    op.drop_column("patch_generation_idempotency_records", "processing_lease_expires_at")
    op.drop_column("patch_generation_idempotency_records", "claim_token")
    op.drop_index(
        "ix_patch_generation_idempotency_records_result_expires_at",
        table_name="patch_generation_idempotency_records",
    )
    op.execute(
        "UPDATE patch_generation_idempotency_records "
        "SET result_expires_at = now() WHERE result_expires_at IS NULL"
    )
    op.alter_column(
        "patch_generation_idempotency_records",
        "result_expires_at",
        new_column_name="expires_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
    )
    op.create_index(
        "ix_patch_generation_idempotency_records_expires_at",
        "patch_generation_idempotency_records",
        ["expires_at"],
    )
