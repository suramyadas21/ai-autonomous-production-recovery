"""Patch proposal repository — owned by Patch and Validation Service.

Only the Patch and Validation Service may use this repository.

See architecture-design.md §13.4.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from patch_validation.db.models import PatchProposal
from shared.db.repository import BaseRepository


class PatchProposalRepository(BaseRepository[PatchProposal]):
    """Repository for PatchProposal entities (owned by Patch and Validation Service)."""

    def __init__(self, session: AsyncSession):
        super().__init__(session, PatchProposal)

    async def list_by_incident(self, incident_id: uuid.UUID) -> list[PatchProposal]:
        """List all patch proposals for an incident."""
        result = await self._session.execute(
            select(PatchProposal)
            .where(PatchProposal.incident_id == incident_id)
            .order_by(PatchProposal.version.desc())
        )
        return list(result.scalars().all())

    async def get_latest_version(self, incident_id: uuid.UUID) -> PatchProposal | None:
        """Get the latest patch version for an incident."""
        result = await self._session.execute(
            select(PatchProposal)
            .where(PatchProposal.incident_id == incident_id)
            .order_by(PatchProposal.version.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, entity_id: uuid.UUID) -> PatchProposal | None:
        return await self._session.get(PatchProposal, entity_id)
