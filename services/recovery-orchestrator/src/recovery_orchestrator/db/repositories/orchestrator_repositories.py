"""Recovery Orchestrator repositories — owned by the Orchestrator.

Includes repositories for Approval, RecoveryExecution, RecoveryVerification,
WorkflowEvent, PolicyDecision, RecoveryPolicy, IncidentReport, and AuditEvent.
Only the Recovery Orchestrator may use these repositories.

See architecture-design.md §13.4.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from recovery_orchestrator.db.models import (
    Approval,
    AuditEvent,
    IncidentReport,
    PolicyDecision,
    RecoveryExecution,
    RecoveryPolicy,
    RecoveryVerification,
    WorkflowEvent,
)
from shared.db.repository import BaseRepository


class ApprovalRepository(BaseRepository[Approval]):
    """Repository for Approval entities (owned by Recovery Orchestrator)."""

    def __init__(self, session: AsyncSession):
        super().__init__(session, Approval)

    async def get_latest_by_patch(self, patch_id: uuid.UUID) -> Approval | None:
        """Get the most recent approval for a patch."""
        result = await self._session.execute(
            select(Approval)
            .where(Approval.patch_id == patch_id)
            .order_by(Approval.decided_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()


class RecoveryExecutionRepository(BaseRepository[RecoveryExecution]):
    """Repository for RecoveryExecution entities (owned by Recovery Orchestrator)."""

    def __init__(self, session: AsyncSession):
        super().__init__(session, RecoveryExecution)

    async def get_by_idempotency_key(self, key: str) -> RecoveryExecution | None:
        """Find an execution by its idempotency key."""
        result = await self._session.execute(
            select(RecoveryExecution).where(RecoveryExecution.idempotency_key == key)
        )
        return result.scalar_one_or_none()

    async def list_by_incident(self, incident_id: uuid.UUID) -> list[RecoveryExecution]:
        """List all executions for an incident."""
        result = await self._session.execute(
            select(RecoveryExecution)
            .where(RecoveryExecution.incident_id == incident_id)
            .order_by(RecoveryExecution.created_at.desc())
        )
        return list(result.scalars().all())


class RecoveryVerificationRepository(BaseRepository[RecoveryVerification]):
    """Repository for RecoveryVerification entities (owned by Orchestrator)."""

    def __init__(self, session: AsyncSession):
        super().__init__(session, RecoveryVerification)

    async def get_by_execution(self, execution_id: uuid.UUID) -> RecoveryVerification | None:
        """Get verification result for an execution."""
        result = await self._session.execute(
            select(RecoveryVerification)
            .where(RecoveryVerification.execution_id == execution_id)
            .limit(1)
        )
        return result.scalar_one_or_none()


class WorkflowEventRepository(BaseRepository[WorkflowEvent]):
    """Repository for WorkflowEvent entities (owned by Recovery Orchestrator).

    Records every state transition with timestamp, incident ID, correlation ID,
    and counter snapshots.
    """

    def __init__(self, session: AsyncSession):
        super().__init__(session, WorkflowEvent)

    async def list_by_incident(self, incident_id: uuid.UUID) -> list[WorkflowEvent]:
        """List all workflow events for an incident in order."""
        result = await self._session.execute(
            select(WorkflowEvent)
            .where(WorkflowEvent.incident_id == incident_id)
            .order_by(WorkflowEvent.created_at.asc())
        )
        return list(result.scalars().all())


class PolicyDecisionRepository(BaseRepository[PolicyDecision]):
    """Repository for PolicyDecision entities (owned by Orchestrator Policy Engine)."""

    def __init__(self, session: AsyncSession):
        super().__init__(session, PolicyDecision)

    async def get_latest_by_patch(self, patch_id: uuid.UUID) -> PolicyDecision | None:
        """Get the most recent policy decision for a patch."""
        result = await self._session.execute(
            select(PolicyDecision)
            .where(PolicyDecision.patch_id == patch_id)
            .order_by(PolicyDecision.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()


class RecoveryPolicyRepository(BaseRepository[RecoveryPolicy]):
    """Repository for RecoveryPolicy entities (owned by Orchestrator Policy Engine).

    Policy rules are configurable and versioned. Changes are restricted
    to authorized administrators and recorded in the audit trail.
    """

    def __init__(self, session: AsyncSession):
        super().__init__(session, RecoveryPolicy)

    async def get_active_policy(self) -> RecoveryPolicy | None:
        """Get the currently active recovery policy."""
        result = await self._session.execute(
            select(RecoveryPolicy)
            .where(RecoveryPolicy.is_active == True)  # noqa: E712
            .order_by(RecoveryPolicy.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_by_version(self, policy_version: str) -> RecoveryPolicy | None:
        """Get a policy by its version string."""
        result = await self._session.execute(
            select(RecoveryPolicy)
            .where(RecoveryPolicy.policy_version == policy_version)
            .limit(1)
        )
        return result.scalar_one_or_none()


class IncidentReportRepository(BaseRepository[IncidentReport]):
    """Repository for IncidentReport entities (owned by Recovery Orchestrator).

    failure_category is scoped to validation-related terminal failures only.
    """

    def __init__(self, session: AsyncSession):
        super().__init__(session, IncidentReport)

    async def get_by_incident(self, incident_id: uuid.UUID) -> IncidentReport | None:
        """Get the report for an incident."""
        result = await self._session.execute(
            select(IncidentReport)
            .where(IncidentReport.incident_id == incident_id)
            .limit(1)
        )
        return result.scalar_one_or_none()


class AuditEventRepository(BaseRepository[AuditEvent]):
    """Repository for AuditEvent entities (owned by Audit Capability).

    Audit records are append-only. This repository does not provide
    update or delete methods.
    """

    def __init__(self, session: AsyncSession):
        super().__init__(session, AuditEvent)

    async def create(self, **kwargs) -> AuditEvent:
        """Create an audit event. No update or delete is permitted."""
        return await super().create(**kwargs)

    async def list_by_incident(self, incident_id: uuid.UUID) -> list[AuditEvent]:
        """List audit events for an incident."""
        result = await self._session.execute(
            select(AuditEvent)
            .where(AuditEvent.incident_id == incident_id)
            .order_by(AuditEvent.created_at.asc())
        )
        return list(result.scalars().all())

    async def update(self, *args, **kwargs):
        raise NotImplementedError("Audit events are append-only and cannot be updated")

    async def delete(self, *args, **kwargs):
        raise NotImplementedError("Audit events are append-only and cannot be deleted")
