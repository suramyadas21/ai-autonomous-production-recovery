"""Validation run repository — owned by Patch and Validation Service.

Only the Patch and Validation Service may use this repository.
failure_category values on ValidationRun are limited to SUBSTANTIVE and
INFRASTRUCTURE_TRANSIENT. The service never writes
VALIDATION_INFRASTRUCTURE_EXHAUSTED to a ValidationRun.

See architecture-design.md §13.4, design.md §5.2.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from patch_validation.db.models import ValidationRun
from shared.db.repository import BaseRepository


class ValidationRunRepository(BaseRepository[ValidationRun]):
    """Repository for ValidationRun entities (owned by Patch and Validation Service)."""

    def __init__(self, session: AsyncSession):
        super().__init__(session, ValidationRun)

    async def list_by_patch(self, patch_id: uuid.UUID) -> list[ValidationRun]:
        """List all validation runs for a patch."""
        result = await self._session.execute(
            select(ValidationRun)
            .where(ValidationRun.patch_id == patch_id)
            .order_by(ValidationRun.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_latest_by_patch(self, patch_id: uuid.UUID) -> ValidationRun | None:
        """Get the most recent validation run for a patch."""
        result = await self._session.execute(
            select(ValidationRun)
            .where(ValidationRun.patch_id == patch_id)
            .order_by(ValidationRun.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_abandoned_by_patch(self, patch_id: uuid.UUID) -> list[ValidationRun]:
        """List all ABANDONED validation runs for a patch (T-39 infrastructure retries)."""
        result = await self._session.execute(
            select(ValidationRun)
            .where(ValidationRun.patch_id == patch_id)
            .where(ValidationRun.validation_status == "ABANDONED")
            .order_by(ValidationRun.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_by_id(self, entity_id: uuid.UUID) -> ValidationRun | None:
        return await self._session.get(ValidationRun, entity_id)
