"""Incident repository — owned by Core API.

Only the Core API may use this repository.
Other services must go through the Core API's defined API contracts.

See architecture-design.md §13.4.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core_api.db.models import Incident, IncidentEvidence
from shared.db.repository import BaseRepository


class IncidentRepository(BaseRepository[Incident]):
    """Repository for Incident entities (owned by Core API)."""

    def __init__(self, session: AsyncSession):
        super().__init__(session, Incident)

    async def get_by_id(self, entity_id: uuid.UUID) -> Incident | None:
        return await self._session.get(Incident, entity_id)

    async def create(
        self,
        application_name: str,
        environment: str,
        error_type: str,
        error_message: str,
        source: str,
        correlation_id: str | None = None,
        **kwargs,
    ) -> Incident:
        return await super().create(
            application_name=application_name,
            environment=environment,
            error_type=error_type,
            error_message=error_message,
            source=source,
            correlation_id=correlation_id,
            **kwargs,
        )

    async def list_by_status(self, status: str, limit: int = 50) -> list[Incident]:
        """List incidents by workflow status, newest first."""
        result = await self._session.execute(
            select(Incident)
            .where(Incident.status == status)
            .order_by(Incident.created_at.desc(), Incident.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_all(self, limit: int = 100, offset: int = 0) -> list[Incident]:
        """List incidents by creation timestamp, newest first."""
        result = await self._session.execute(
            select(Incident)
            .order_by(Incident.created_at.desc(), Incident.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def update_status(self, incident: Incident, status: str) -> Incident:
        """Update incident workflow status."""
        incident.status = status
        await self._session.flush()
        return incident


class IncidentEvidenceRepository(BaseRepository[IncidentEvidence]):
    """Repository for IncidentEvidence entities (owned by Core API)."""

    def __init__(self, session: AsyncSession):
        super().__init__(session, IncidentEvidence)

    async def list_by_incident(self, incident_id: uuid.UUID) -> list[IncidentEvidence]:
        """List all evidence for an incident."""
        result = await self._session.execute(
            select(IncidentEvidence).where(IncidentEvidence.incident_id == incident_id)
        )
        return list(result.scalars().all())
