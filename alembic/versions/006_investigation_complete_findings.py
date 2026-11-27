"""Persist complete validated Investigation output independently of idempotency.

Revision ID: 006
Revises: 005
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "006"
down_revision: Union[str, None] = "005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("investigations", sa.Column("relevant_files", sa.JSON(), nullable=True))
    op.add_column("investigations", sa.Column("potential_risks", sa.JSON(), nullable=True))
    op.add_column("investigations", sa.Column("missing_information", sa.JSON(), nullable=True))
    op.add_column(
        "investigations",
        sa.Column("requires_human_review", sa.Boolean(), nullable=True),
    )

    # Backfill only from a completed result whose snapshot explicitly names
    # this Investigation. Never infer missing fields or use a reclaimed key's
    # unrelated current snapshot.
    connection = op.get_bind()
    idempotency_records = sa.table(
        "investigation_idempotency_records",
        sa.column("result_reference", sa.Uuid()),
        sa.column("execution_status", sa.String()),
        sa.column("result_snapshot", sa.JSON()),
    )
    investigations = sa.table(
        "investigations",
        sa.column("id", sa.Uuid()),
        sa.column("relevant_files", sa.JSON()),
        sa.column("potential_risks", sa.JSON()),
        sa.column("missing_information", sa.JSON()),
        sa.column("requires_human_review", sa.Boolean()),
    )
    records = connection.execute(
        sa.select(
            idempotency_records.c.result_reference,
            idempotency_records.c.result_snapshot,
        ).where(
            idempotency_records.c.execution_status == "COMPLETED",
            idempotency_records.c.result_reference.is_not(None),
            idempotency_records.c.result_snapshot.is_not(None),
        )
    )
    for investigation_id, snapshot in records:
        if not isinstance(snapshot, dict):
            continue
        if snapshot.get("investigation_id") != str(investigation_id):
            continue
        relevant_files = snapshot.get("relevant_files")
        potential_risks = snapshot.get("potential_risks")
        missing_information = snapshot.get("missing_information")
        requires_human_review = snapshot.get("requires_human_review")
        if not all(
            isinstance(value, list)
            for value in (relevant_files, potential_risks, missing_information)
        ) or not isinstance(requires_human_review, bool):
            continue
        connection.execute(
            investigations.update()
            .where(investigations.c.id == investigation_id)
            .values(
                relevant_files=relevant_files,
                potential_risks=potential_risks,
                missing_information=missing_information,
                requires_human_review=requires_human_review,
            )
        )


def downgrade() -> None:
    op.drop_column("investigations", "requires_human_review")
    op.drop_column("investigations", "missing_information")
    op.drop_column("investigations", "potential_risks")
    op.drop_column("investigations", "relevant_files")
