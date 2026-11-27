"""Repository for AI Investigation Service-owned provider attempts."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ai_investigation.db.models import (
    Investigation,
    InvestigationAttempt,
    InvestigationAttemptStatus,
    InvestigationFailureCategory,
)
from shared.db.repository import BaseRepository

_SAFE_FAILURE_MESSAGES = {
    InvestigationFailureCategory.INVALID_RESPONSE: "AI provider response was invalid",
    InvestigationFailureCategory.PROVIDER_TIMEOUT: "AI provider timed out",
    InvestigationFailureCategory.PROVIDER_UNAVAILABLE: "AI provider unavailable",
    InvestigationFailureCategory.PROVIDER_ERROR: "AI provider unavailable",
}


class InvestigationAttemptRepository(BaseRepository[InvestigationAttempt]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, InvestigationAttempt)

    async def start(
        self,
        *,
        incident_id: uuid.UUID,
        idempotency_record_id: uuid.UUID | None,
        provider_name: str | None,
        model_name: str | None,
        started_at: datetime,
    ) -> InvestigationAttempt:
        attempt = InvestigationAttempt(
            incident_id=incident_id,
            idempotency_record_id=idempotency_record_id,
            status=InvestigationAttemptStatus.PROCESSING,
            provider_name=provider_name,
            model_name=model_name,
            started_at=started_at,
        )
        self._session.add(attempt)
        await self._session.flush()
        return attempt

    async def succeed(
        self,
        attempt: InvestigationAttempt,
        investigation: Investigation,
        *,
        prompt_version: str | None,
        completed_at: datetime,
    ) -> None:
        attempt.status = InvestigationAttemptStatus.SUCCEEDED
        attempt.investigation_id = investigation.id
        attempt.provider_name = investigation.provider_name
        attempt.model_name = investigation.model_name
        attempt.prompt_version = prompt_version
        attempt.completed_at = completed_at
        await self._session.flush()

    async def fail(
        self,
        attempt: InvestigationAttempt,
        *,
        category: InvestigationFailureCategory,
        completed_at: datetime,
    ) -> None:
        attempt.status = InvestigationAttemptStatus.FAILED
        attempt.failure_category = category
        attempt.failure_message = _SAFE_FAILURE_MESSAGES[category]
        attempt.completed_at = completed_at
        await self._session.flush()
