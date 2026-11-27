"""Core API owned tables: Incident, IncidentEvidence, IdempotencyRecord.

Data ownership: Core API — Incident registration, incident metadata, and
idempotency records for Core API operations.
No other service may directly access these tables.
Cross-service access is through defined APIs or internal contracts.

See architecture-design.md §13.4, §5.4.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import Enum, ForeignKey, JSON, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from shared.db.base import Base, TimestampMixin, UUIDPrimaryKey
from shared.models.workflow import ExecutionMode, WorkflowState


class IdempotencyStatus(str, PyEnum):
    """Execution status lifecycle for IdempotencyRecord.

    architecture-design.md §5.4, §7.5:
      PROCESSING → inserted atomically before any resource is created.
      COMPLETED  → updated in the same transaction that creates the resource.
      CONFLICT   → same key presented with a different request fingerprint.
    """

    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    CONFLICT = "CONFLICT"


class IdempotencyRecord(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores idempotency keys, request fingerprints and result snapshots.

    Owned by: Core API
    architecture-design.md §5.4, §7.5, §13.4.

    Unique constraint on (idempotency_key, operation_type) is enforced at
    the database level to prevent concurrent duplicate inserts.
    """

    __tablename__ = "idempotency_records"

    idempotency_key: Mapped[str] = mapped_column(String(512), nullable=False)
    operation_type: Mapped[str] = mapped_column(String(100), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    execution_status: Mapped[IdempotencyStatus] = mapped_column(
        Enum(IdempotencyStatus, name="idempotency_status"),
        nullable=False,
        default=IdempotencyStatus.PROCESSING,
    )
    result_reference: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    result_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            "operation_type",
            name="uq_idempotency_key_operation_type",
        ),
    )


class Incident(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores incident details, application information, environment, and current status.

    Owned by: Core API
    """

    __tablename__ = "incidents"

    application_name: Mapped[str] = mapped_column(String(255), nullable=False)
    environment: Mapped[str] = mapped_column(String(100), nullable=False)
    error_type: Mapped[str] = mapped_column(String(255), nullable=False)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)

    # Workflow state (design.md §3.4)
    status: Mapped[WorkflowState] = mapped_column(
        Enum(WorkflowState, name="incident_status"),
        nullable=False,
        default=WorkflowState.DETECTED,
        server_default=WorkflowState.DETECTED.value,
    )

    # Operating mode at time of incident
    execution_mode: Mapped[ExecutionMode] = mapped_column(
        Enum(ExecutionMode, name="execution_mode"),
        nullable=False,
        default=ExecutionMode.HUMAN_APPROVED,
        server_default=ExecutionMode.HUMAN_APPROVED.value,
    )

    # Correlation ID for traceability
    correlation_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    evidence: Mapped[list["IncidentEvidence"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan"
    )


class IncidentEvidence(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores references to logs, error details, screenshots, and other evidence.

    Owned by: Core API
    """

    __tablename__ = "incident_evidence"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    evidence_type: Mapped[str] = mapped_column(String(100), nullable=False)
    evidence_reference: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    incident: Mapped["Incident"] = relationship(back_populates="evidence")
