"""Idempotency repository owned by Patch and Validation Service."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from patch_validation.db.models import (
    PatchGenerationIdempotencyRecord,
    PatchIdempotencyStatus,
)


class PatchIdempotencyOwnershipLostError(RuntimeError):
    """Raised when a request no longer owns its PROCESSING claim."""


class PatchGenerationIdempotencyRepository:
    OPERATION_GENERATE_PATCH = "GENERATE_PATCH"

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, key: str) -> PatchGenerationIdempotencyRecord | None:
        result = await self._session.execute(
            select(PatchGenerationIdempotencyRecord)
            .where(
                PatchGenerationIdempotencyRecord.idempotency_key == key,
                PatchGenerationIdempotencyRecord.operation_type
                == self.OPERATION_GENERATE_PATCH,
            )
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def get_by_id(
        self, record_id: uuid.UUID
    ) -> PatchGenerationIdempotencyRecord | None:
        result = await self._session.execute(
            select(PatchGenerationIdempotencyRecord)
            .where(PatchGenerationIdempotencyRecord.id == record_id)
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def claim(
        self,
        *,
        key: str,
        fingerprint: str,
        processing_lease_expires_at: datetime,
    ) -> tuple[PatchGenerationIdempotencyRecord | None, bool]:
        """Atomically claim a key or return its existing, unexpired claim."""
        try:
            async with self._session.begin_nested():
                record = PatchGenerationIdempotencyRecord(
                    idempotency_key=key,
                    operation_type=self.OPERATION_GENERATE_PATCH,
                    request_fingerprint=fingerprint,
                    execution_status=PatchIdempotencyStatus.PROCESSING,
                    claim_token=uuid.uuid4(),
                    processing_lease_expires_at=processing_lease_expires_at,
                    result_expires_at=None,
                )
                self._session.add(record)
                await self._session.flush()
            return record, True
        except IntegrityError:
            existing = await self.get(key)
            if existing is None or existing.request_fingerprint != fingerprint:
                return existing, False
            if existing.execution_status == PatchIdempotencyStatus.PROCESSING:
                if self._lease_is_expired(existing):
                    return await self._reclaim_processing(
                        existing, fingerprint, processing_lease_expires_at
                    )
                return existing, False
            if self._result_is_expired(existing):
                return await self._reclaim_terminal(
                    existing,
                    fingerprint,
                    processing_lease_expires_at,
                )
            return existing, False

    async def attach_attempt(
        self,
        record: PatchGenerationIdempotencyRecord,
        claim_token: uuid.UUID,
        patch_id: uuid.UUID,
    ) -> bool:
        result = await self._session.execute(
            update(PatchGenerationIdempotencyRecord)
            .where(
                PatchGenerationIdempotencyRecord.id == record.id,
                PatchGenerationIdempotencyRecord.execution_status
                == PatchIdempotencyStatus.PROCESSING,
                PatchGenerationIdempotencyRecord.claim_token == claim_token,
                PatchGenerationIdempotencyRecord.processing_lease_expires_at
                > datetime.now(timezone.utc),
            )
            .values(attempt_reference=patch_id)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            await self._session.refresh(record)
            return True
        return False

    async def renew_processing_lease(
        self,
        record: PatchGenerationIdempotencyRecord,
        claim_token: uuid.UUID,
        processing_lease_expires_at: datetime,
    ) -> bool:
        now = datetime.now(timezone.utc)
        result = await self._session.execute(
            update(PatchGenerationIdempotencyRecord)
            .where(
                PatchGenerationIdempotencyRecord.id == record.id,
                PatchGenerationIdempotencyRecord.execution_status
                == PatchIdempotencyStatus.PROCESSING,
                PatchGenerationIdempotencyRecord.claim_token == claim_token,
                PatchGenerationIdempotencyRecord.processing_lease_expires_at > now,
            )
            .values(processing_lease_expires_at=processing_lease_expires_at)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    async def complete(
        self,
        record: PatchGenerationIdempotencyRecord,
        claim_token: uuid.UUID,
        patch_id: uuid.UUID,
        response_snapshot: dict,
        result_expires_at: datetime,
    ) -> bool:
        result = await self._session.execute(
            update(PatchGenerationIdempotencyRecord)
            .where(
                PatchGenerationIdempotencyRecord.id == record.id,
                PatchGenerationIdempotencyRecord.execution_status
                == PatchIdempotencyStatus.PROCESSING,
                PatchGenerationIdempotencyRecord.claim_token == claim_token,
                PatchGenerationIdempotencyRecord.processing_lease_expires_at
                > datetime.now(timezone.utc),
            )
            .values(
                execution_status=PatchIdempotencyStatus.COMPLETED,
                result_reference=patch_id,
                attempt_reference=patch_id,
                result_snapshot=response_snapshot,
                result_expires_at=result_expires_at,
                processing_lease_expires_at=None,
            )
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    async def fail(
        self,
        record: PatchGenerationIdempotencyRecord,
        claim_token: uuid.UUID,
        patch_id: uuid.UUID | None,
        response_snapshot: dict,
        result_expires_at: datetime,
    ) -> bool:
        result = await self._session.execute(
            update(PatchGenerationIdempotencyRecord)
            .where(
                PatchGenerationIdempotencyRecord.id == record.id,
                PatchGenerationIdempotencyRecord.execution_status
                == PatchIdempotencyStatus.PROCESSING,
                PatchGenerationIdempotencyRecord.claim_token == claim_token,
                PatchGenerationIdempotencyRecord.processing_lease_expires_at
                > datetime.now(timezone.utc),
            )
            .values(
                execution_status=PatchIdempotencyStatus.FAILED,
                result_reference=None,
                attempt_reference=patch_id,
                result_snapshot=response_snapshot,
                result_expires_at=result_expires_at,
                processing_lease_expires_at=None,
            )
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    async def _reclaim_processing(
        self,
        record: PatchGenerationIdempotencyRecord,
        fingerprint: str,
        processing_lease_expires_at: datetime,
    ) -> tuple[PatchGenerationIdempotencyRecord | None, bool]:
        claim_token = uuid.uuid4()
        result = await self._session.execute(
            update(PatchGenerationIdempotencyRecord)
            .where(
                PatchGenerationIdempotencyRecord.id == record.id,
                PatchGenerationIdempotencyRecord.request_fingerprint == fingerprint,
                PatchGenerationIdempotencyRecord.execution_status
                == PatchIdempotencyStatus.PROCESSING,
                PatchGenerationIdempotencyRecord.processing_lease_expires_at
                < datetime.now(timezone.utc),
                # The attempt pointer is attached and committed before the
                # provider call. Once present, expiry cannot prove the provider
                # stopped, so only explicit reconciliation may release it.
                PatchGenerationIdempotencyRecord.attempt_reference.is_(None),
            )
            .values(
                claim_token=claim_token,
                processing_lease_expires_at=processing_lease_expires_at,
                result_expires_at=None,
                attempt_reference=None,
                result_reference=None,
                result_snapshot=None,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            await self._session.refresh(record)
            return record, True
        return await self.get(record.idempotency_key), False

    async def _reclaim_terminal(
        self,
        record: PatchGenerationIdempotencyRecord,
        fingerprint: str,
        processing_lease_expires_at: datetime,
    ) -> tuple[PatchGenerationIdempotencyRecord | None, bool]:
        claim_token = uuid.uuid4()
        now = datetime.now(timezone.utc)
        result = await self._session.execute(
            update(PatchGenerationIdempotencyRecord)
            .where(
                PatchGenerationIdempotencyRecord.id == record.id,
                PatchGenerationIdempotencyRecord.request_fingerprint == fingerprint,
                PatchGenerationIdempotencyRecord.execution_status.in_(
                    (PatchIdempotencyStatus.COMPLETED, PatchIdempotencyStatus.FAILED)
                ),
                PatchGenerationIdempotencyRecord.result_expires_at < now,
            )
            .values(
                execution_status=PatchIdempotencyStatus.PROCESSING,
                claim_token=claim_token,
                processing_lease_expires_at=processing_lease_expires_at,
                result_expires_at=None,
                attempt_reference=None,
                result_reference=None,
                result_snapshot=None,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            await self._session.refresh(record)
            return record, True
        return await self.get(record.idempotency_key), False

    @staticmethod
    def _is_expired(value: datetime | None) -> bool:
        if value is None:
            return False
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) > value

    @classmethod
    def _lease_is_expired(cls, record: PatchGenerationIdempotencyRecord) -> bool:
        # PROCESSING rows without a lease predate migration 008. They remain
        # non-reclaimable until explicitly reconciled, which is fail-safe.
        return cls._is_expired(record.processing_lease_expires_at)

    @classmethod
    def _result_is_expired(cls, record: PatchGenerationIdempotencyRecord) -> bool:
        return cls._is_expired(record.result_expires_at)
