"""Idempotency repository owned by the AI Investigation Service."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ai_investigation.db.models import (
    InvestigationIdempotencyRecord,
    InvestigationIdempotencyStatus,
)


class InvestigationIdempotencyRepository:
    OPERATION_INVESTIGATE = "INVESTIGATE_INCIDENT"

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, key: str) -> InvestigationIdempotencyRecord | None:
        result = await self._session.execute(
            select(InvestigationIdempotencyRecord)
            .where(
                InvestigationIdempotencyRecord.idempotency_key == key,
                InvestigationIdempotencyRecord.operation_type == self.OPERATION_INVESTIGATE,
            )
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def claim(
        self,
        *,
        key: str,
        fingerprint: str,
        expires_at: datetime,
    ) -> tuple[InvestigationIdempotencyRecord | None, bool]:
        try:
            async with self._session.begin_nested():
                record = InvestigationIdempotencyRecord(
                    idempotency_key=key,
                    operation_type=self.OPERATION_INVESTIGATE,
                    request_fingerprint=fingerprint,
                    execution_status=InvestigationIdempotencyStatus.PROCESSING,
                    expires_at=expires_at,
                )
                self._session.add(record)
                await self._session.flush()
            return record, True
        except IntegrityError:
            existing = await self.get(key)
            if existing is None:
                raise
            # A key's request identity is immutable, including after expiry.
            # Expiry permits retrying the same request, never reusing a key
            # for a different request.
            if existing.request_fingerprint != fingerprint:
                return existing, False
            if self._is_expired(existing):
                return await self._reclaim(existing, fingerprint, expires_at)
            return existing, False

    async def complete(
        self,
        record: InvestigationIdempotencyRecord,
        investigation_id: uuid.UUID,
        attempt_id: uuid.UUID,
        response_snapshot: dict,
    ) -> None:
        record.execution_status = InvestigationIdempotencyStatus.COMPLETED
        record.result_reference = investigation_id
        record.attempt_reference = attempt_id
        record.result_snapshot = response_snapshot
        await self._session.flush()

    async def attach_attempt(
        self, record: InvestigationIdempotencyRecord, attempt_id: uuid.UUID
    ) -> None:
        record.attempt_reference = attempt_id
        await self._session.flush()

    async def fail(
        self,
        record: InvestigationIdempotencyRecord,
        attempt_id: uuid.UUID,
        status_code: int,
        detail: str,
    ) -> None:
        record.execution_status = InvestigationIdempotencyStatus.FAILED
        record.attempt_reference = attempt_id
        record.result_reference = None
        record.result_snapshot = {"status_code": status_code, "detail": detail}
        await self._session.flush()

    async def _reclaim(
        self,
        record: InvestigationIdempotencyRecord,
        fingerprint: str,
        expires_at: datetime,
    ) -> tuple[InvestigationIdempotencyRecord | None, bool]:
        cutoff = datetime.now(timezone.utc)
        result = await self._session.execute(
            update(InvestigationIdempotencyRecord)
            .where(
                InvestigationIdempotencyRecord.id == record.id,
                InvestigationIdempotencyRecord.expires_at < cutoff,
            )
            .values(
                request_fingerprint=fingerprint,
                execution_status=InvestigationIdempotencyStatus.PROCESSING,
                result_reference=None,
                result_snapshot=None,
                expires_at=expires_at,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            await self._session.refresh(record)
            return record, True
        return await self.get(record.idempotency_key), False

    @staticmethod
    def _is_expired(record: InvestigationIdempotencyRecord) -> bool:
        expires_at = record.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) > expires_at
