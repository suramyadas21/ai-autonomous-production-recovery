"""Persist patch-generation prompt version for traceability.

Revision ID: 005
Revises: 004
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "patch_proposals",
        sa.Column("prompt_version", sa.String(100), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("patch_proposals", "prompt_version")
