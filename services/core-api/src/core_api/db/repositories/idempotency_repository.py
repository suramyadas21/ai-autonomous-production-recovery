"""IdempotencyRecord repository — owned by Core API.

Implements the persistent idempotency mechanism described in
architecture-design.md §7.5 and §5.4.

Concurrency safety:
  The UNIQUE constraint on (idempotency_key, operation_type) is enforced
  at the database level.  The insert_processing() method attempts to INSERT
  a PROCESSING record.  If two concurrent requests race, only one succeeds;
  the other catches IntegrityError and reads the existing record instead.
  This eliminates the check-then-act race condition entirely.

Lifecycle:
  PROCESSING → caller owns the operation → create resource → COMPLETED
  PROCESSING → process dies           → record stays PROCESSING → 409 on retry
  COMPLETED  → caller repeats request → snapshot returned verbatim
  CONFLICT   → different fingerprint  → 409 returned
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core_api.db.models import IdempotencyRecord, IdempotencyStatus


class _ReclaimFailed(Exception):
    """Internal signal that reclaim_expired did not match any rows."""

    pass


class IdempotencyRepository:
    """Repository for IdempotencyRecord entities.

    Only the Core API may use this repository.
    See architecture-design.md §13.4.
    """

    OPERATION_CREATE_INCIDENT = "CREATE_INCIDENT"

    def __init__(self, session: AsyncSession):
        self._session = session

    async def insert_processing(
        self,
        idempotency_key: str,
        operation_type: str,
        request_fingerprint: str,
        expires_at: datetime,
    ) -> tuple[IdempotencyRecord, bool]:
        """Attempt to insert a PROCESSING record atomically.

        Returns (record, True) when this caller successfully claimed the key.
        Returns (record, False) when another record already existed.

        Uses a database SAVEPOINT so that an IntegrityError from the unique
        constraint rolls back only the failed INSERT, not the outer session.
        This keeps the shared test session healthy across sequential requests.
        """
        # Use a nested transaction (SAVEPOINT) so a unique-constraint violation
        # only aborts the inner block, leaving the outer session usable.
        try:
            async with self._session.begin_nested():
                record = IdempotencyRecord(
                    idempotency_key=idempotency_key,
                    operation_type=operation_type,
                    request_fingerprint=request_fingerprint,
                    execution_status=IdempotencyStatus.PROCESSING,
                    expires_at=expires_at,
                )
                self._session.add(record)
                await self._session.flush()
            # INSERT succeeded — this caller owns the operation.
            return record, True
        except IntegrityError:
            # The SAVEPOINT was rolled back; the outer session is intact.
            # Read the existing record.
            existing = await self.get(idempotency_key, operation_type)
            return existing, False  # type: ignore[return-value]

    async def get(
        self,
        idempotency_key: str,
        operation_type: str,
    ) -> Optional[IdempotencyRecord]:
        """Retrieve an existing record by (key, operation_type).

        Uses populate_existing=True to force a fresh database read,
        overwriting any stale object in the ORM identity map.
        """
        result = await self._session.execute(
            select(IdempotencyRecord)
            .where(IdempotencyRecord.idempotency_key == idempotency_key)
            .where(IdempotencyRecord.operation_type == operation_type)
            .limit(1)
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def mark_completed(
        self,
        record: IdempotencyRecord,
        result_reference: uuid.UUID,
        result_snapshot: dict,
    ) -> IdempotencyRecord:
        """Transition the record to COMPLETED with result data.

        Called in the same transaction that creates the resource so that
        the resource and idempotency record are always in sync.
        """
        record.execution_status = IdempotencyStatus.COMPLETED
        record.result_reference = result_reference
        record.result_snapshot = result_snapshot
        await self._session.flush()
        return record

    async def mark_conflict(
        self,
        record: IdempotencyRecord,
    ) -> IdempotencyRecord:
        """Transition the record to CONFLICT.

        Called when the same key is presented with a different fingerprint.
        Only transitions a COMPLETED record; CONFLICT is not written over
        an already-CONFLICT record.
        """
        if record.execution_status == IdempotencyStatus.COMPLETED:
            record.execution_status = IdempotencyStatus.CONFLICT
            await self._session.flush()
        return record

    async def reclaim_expired(
        self,
        record: IdempotencyRecord,
        request_fingerprint: str,
        expires_at: datetime,
    ) -> tuple[IdempotencyRecord | None, bool]:
        """Reclaim an expired record by atomically updating it to PROCESSING.

        Uses a conditional UPDATE within a SAVEPOINT:
            UPDATE idempotency_records
            SET execution_status = 'PROCESSING',
                request_fingerprint = :new_fp,
                expires_at = :new_exp,
                result_reference = NULL,
                result_snapshot = NULL
            WHERE id = :record_id AND expires_at < :cutoff

        The WHERE clause ensures only expired records are reclaimed,
        regardless of their current status (COMPLETED, CONFLICT, or
        PROCESSING).  This is consistent with AD §5.4: "A request with
        an expired key is treated as a fresh operation."

        Concurrency safety (PostgreSQL READ COMMITTED):
        - The UPDATE acquires a row-level lock.
        - A concurrent UPDATE on the same row blocks until the first
          transaction commits.
        - After the first transaction commits, expires_at is in the
          future, so the second UPDATE's WHERE clause does not match
          (rowcount == 0).  The second caller re-reads and follows
          normal COMPLETED/PROCESSING logic.

        Returns (record, True) when this caller successfully reclaimed.
        Returns (existing_record, False) when reclaim failed.
        """
        cutoff = datetime.now(timezone.utc)

        try:
            async with self._session.begin_nested():
                result = await self._session.execute(
                    update(IdempotencyRecord)
                    .where(IdempotencyRecord.id == record.id)
                    .where(IdempotencyRecord.expires_at < cutoff)
                    .values(
                        execution_status=IdempotencyStatus.PROCESSING,
                        request_fingerprint=request_fingerprint,
                        expires_at=expires_at,
                        result_reference=None,
                        result_snapshot=None,
                    )
                    .execution_options(synchronize_session=False)
                )

                if result.rowcount == 0:
                    # Not expired anymore, or already reclaimed by another caller
                    raise _ReclaimFailed()

                # UPDATE succeeded — refresh ORM object to see new values
                await self._session.refresh(record)
                return record, True
        except (IntegrityError, _ReclaimFailed):
            # SAVEPOINT rolled back; outer session is intact.
            # Re-read the current state of the record.
            existing = await self.get(record.idempotency_key, record.operation_type)
            return existing, False

    def is_expired(self, record: IdempotencyRecord) -> bool:
        """Return True if the record's retention period has elapsed."""
        now = datetime.now(timezone.utc)
        # Normalise to UTC-aware for comparison
        expires = record.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return now > expires
