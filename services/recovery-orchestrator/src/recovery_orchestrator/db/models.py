"""Recovery Orchestrator owned tables.

Data ownership: Recovery Orchestrator — Workflow state, execution decisions
and recovery coordination. Includes:
- Approval (operator decisions)
- RecoveryExecution (patch application and rollback details)
- RecoveryVerification (health-check results and recovery outcomes)
- WorkflowEvent (incident state transitions)
- PolicyDecision (risk evaluation and policy results)
- IncidentReport (generated recovery reports)

No other service may directly access these tables.

See architecture-design.md §13.4, §5.4.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Enum,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from shared.db.base import Base, TimestampMixin, UUIDPrimaryKey
from shared.models.incident import ApprovalDecision
from shared.models.validation import ReportFailureCategory
from shared.models.workflow import ExecutionMode, WorkflowState


class Approval(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores operator decisions and approval history.

    Owned by: Recovery Orchestrator
    """

    __tablename__ = "approvals"

    patch_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("patch_proposals.id"), nullable=False
    )
    patch_version: Mapped[int] = mapped_column(Integer, nullable=False)
    validation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("validation_runs.id"), nullable=False
    )
    operator_id: Mapped[str] = mapped_column(String(255), nullable=False)
    decision: Mapped[ApprovalDecision] = mapped_column(
        Enum(ApprovalDecision, name="approval_decision"),
        nullable=False,
    )
    comments: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))


class RecoveryExecution(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores patch application and recovery execution details.

    Owned by: Recovery Orchestrator
    """

    __tablename__ = "recovery_executions"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id"), nullable=False
    )
    patch_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("patch_proposals.id"), nullable=False
    )
    patch_version: Mapped[int] = mapped_column(Integer, nullable=False)
    validation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("validation_runs.id"), nullable=False
    )
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("approvals.id"), nullable=True
    )
    execution_mode: Mapped[ExecutionMode] = mapped_column(
        Enum(ExecutionMode, name="execution_mode_exec"),
        nullable=False,
    )
    execution_status: Mapped[str] = mapped_column(String(50), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(nullable=True)

    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_execution_idempotency_key"),
    )


class RecoveryVerification(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores health-check results and recovery outcomes.

    Owned by: Recovery Orchestrator (Recovery Verification Module)
    """

    __tablename__ = "recovery_verifications"

    execution_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("recovery_executions.id"), nullable=False
    )
    verification_status: Mapped[str] = mapped_column(String(50), nullable=False)
    health_check_results: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(nullable=True)


class WorkflowEvent(Base, UUIDPrimaryKey, TimestampMixin):
    """Records incident state transitions and workflow events.

    Owned by: Recovery Orchestrator
    Every transition must include a timestamp, incident ID and correlation ID.
    """

    __tablename__ = "workflow_events"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id"), nullable=False
    )
    from_state: Mapped[WorkflowState | None] = mapped_column(
        Enum(WorkflowState, name="workflow_state_from"),
        nullable=True,
    )
    to_state: Mapped[WorkflowState] = mapped_column(
        Enum(WorkflowState, name="workflow_state_to"),
        nullable=False,
    )
    transition_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Counter snapshot at time of transition (design.md §7.3)
    investigation_attempt_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    patch_gen_attempt_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    validation_attempt_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rework_attempt_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recovery_attempt_count: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PolicyDecision(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores risk evaluation and policy results.

    Owned by: Recovery Orchestrator (Policy Engine Module)
    """

    __tablename__ = "policy_decisions"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id"), nullable=False
    )
    patch_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("patch_proposals.id"), nullable=False
    )
    patch_version: Mapped[int] = mapped_column(Integer, nullable=False)
    validation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("validation_runs.id"), nullable=False
    )
    source_revision: Mapped[str] = mapped_column(String(255), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(50), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(50), nullable=False)
    decision: Mapped[str] = mapped_column(String(50), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evaluation_results: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class IncidentReport(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores generated recovery reports.

    Owned by: Recovery Orchestrator

    failure_category is scoped to validation-related terminal failures only.
    SUBSTANTIVE: T-12 caused terminal VALIDATION_FAILED path that exhausted rework.
    VALIDATION_INFRASTRUCTURE_EXHAUSTED: set by Orchestrator when T-40 fires.
    null: successful recovery, authorized closures, and non-validation FAILED paths.
    For non-validation FAILED paths, the terminal state transition and linked
    WorkflowEvent and AuditEvent records preserve the specific failure reason.
    """

    __tablename__ = "incident_reports"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id"), nullable=False
    )
    report_status: Mapped[str] = mapped_column(String(50), nullable=False)

    failure_category: Mapped[ReportFailureCategory | None] = mapped_column(
        Enum(ReportFailureCategory, name="report_failure_category"),
        nullable=True,
    )

    investigation_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    patch_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("patch_proposals.id"), nullable=True
    )
    patch_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    validation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("validation_runs.id"), nullable=True
    )
    validation_outcome: Mapped[str | None] = mapped_column(String(50), nullable=True)
    policy_decision_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_outcome: Mapped[str | None] = mapped_column(String(50), nullable=True)
    execution_outcome: Mapped[str | None] = mapped_column(String(50), nullable=True)
    rollback_outcome: Mapped[str | None] = mapped_column(String(50), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))


class AuditEvent(Base, UUIDPrimaryKey, TimestampMixin):
    """Records security-sensitive actions and policy decisions.

    Owned by: Audit Capability (shared infrastructure).

    Append-only enforcement is at the application layer only:
    AuditEventRepository.update() and AuditEventRepository.delete() both
    raise NotImplementedError. There is no database-level trigger or
    permission restriction enforcing this in the initial local implementation.
    """

    __tablename__ = "audit_events"

    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("incidents.id"), nullable=True
    )
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    action: Mapped[str] = mapped_column(String(255), nullable=False)
    outcome: Mapped[str] = mapped_column(String(50), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class RecoveryPolicy(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores configurable risk and execution policies.

    Owned by: Recovery Orchestrator (Policy Engine Module)

    Policy rules are configurable and versioned. Changes are restricted
    to authorized administrators and recorded in the audit trail.
    Risk thresholds and permitted file categories are defined in
    configuration rather than embedded in AI-generated responses.

    See architecture-design.md §5.2, §11.6, §13.4.
    """

    __tablename__ = "recovery_policies"

    policy_version: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Risk thresholds and execution rules stored as structured JSON
    # Includes: permitted file categories, risk thresholds, autonomous
    # execution eligibility rules, rework limits, etc.
    rules: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Whether this policy version is active
    is_active: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )

    # Administrator who created or modified this policy version
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)

