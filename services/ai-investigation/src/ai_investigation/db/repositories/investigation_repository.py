"""Investigation repository — owned by AI Investigation Service.

Only the AI Investigation Service may use this repository.
Other services must go through the defined service contract.

See architecture-design.md §13.4.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_investigation.db.models import Investigation
from shared.db.repository import BaseRepository


class InvestigationRepository(BaseRepository[Investigation]):
    """Repository for Investigation entities (owned by AI Investigation Service)."""

    def __init__(self, session: AsyncSession):
        super().__init__(session, Investigation)

    async def create_result(
        self,
        *,
        incident_id: uuid.UUID,
        provider_name: str,
        model_name: str,
        probable_root_cause: str,
        confidence: float | None,
        findings: list[str],
        recommendations: list[str],
        relevant_files: list[str],
        potential_risks: list[str],
        missing_information: list[str],
        requires_human_review: bool,
        source_revision: str | None,
        prompt_version: str | None,
    ) -> Investigation:
        """Persist all validated output fields in the owned Investigation row."""
        return await self.create(
            incident_id=incident_id,
            provider_name=provider_name,
            model_name=model_name,
            probable_root_cause=probable_root_cause,
            confidence=confidence,
            findings=findings,
            recommendations=recommendations,
            relevant_files=relevant_files,
            potential_risks=potential_risks,
            missing_information=missing_information,
            requires_human_review=requires_human_review,
            source_revision=source_revision,
            prompt_version=prompt_version,
        )

    async def list_by_incident(self, incident_id: uuid.UUID) -> list[Investigation]:
        """List all investigations for an incident."""
        result = await self._session.execute(
            select(Investigation)
            .where(Investigation.incident_id == incident_id)
            .order_by(Investigation.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_latest_by_incident(self, incident_id: uuid.UUID) -> Investigation | None:
        """Get the most recent investigation for an incident."""
        result = await self._session.execute(
            select(Investigation)
            .where(Investigation.incident_id == incident_id)
            .order_by(Investigation.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_by_incident_and_id(
        self, incident_id: uuid.UUID, investigation_id: uuid.UUID
    ) -> Investigation | None:
        """Retrieve an owned investigation only when it belongs to this incident."""
        result = await self._session.execute(
            select(Investigation).where(
                Investigation.id == investigation_id,
                Investigation.incident_id == incident_id,
            )
        )
        return result.scalar_one_or_none()
