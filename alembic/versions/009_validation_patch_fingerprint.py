"""Store generation path allowlists and validation proposal fingerprints.

Revision ID: 009
Revises: 008
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # This records path names only; raw source context is intentionally not
    # copied into the proposal record.
    op.add_column(
        "patch_proposals",
        sa.Column("permitted_paths", sa.JSON(), nullable=True),
    )
    # Historical ValidationRun rows cannot be backfilled reliably because the
    # proposal may have changed since those runs were recorded.
    op.add_column(
        "validation_runs",
        sa.Column("patch_fingerprint", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("validation_runs", "patch_fingerprint")
    op.drop_column("patch_proposals", "permitted_paths")
