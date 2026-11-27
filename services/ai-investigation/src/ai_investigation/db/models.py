"""AI Investigation Service owned table: Investigation.

Data ownership: AI Investigation Service — Investigation results and AI provider metadata.
No other service may directly access this table.

See architecture-design.md §13.4, §5.4.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import (
    Enum,
    Float,
    ForeignKey,
    Index,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from shared.db.base import Base, TimestampMixin, UUIDPrimaryKey


class InvestigationIdempotencyStatus(str, PyEnum):
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CONFLICT = "CONFLICT"


class InvestigationAttemptStatus(str, PyEnum):
    PROCESSING = "PROCESSING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class InvestigationFailureCategory(str, PyEnum):
    INVALID_RESPONSE = "INVALID_RESPONSE"
    PROVIDER_TIMEOUT = "PROVIDER_TIMEOUT"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    PROVIDER_ERROR = "PROVIDER_ERROR"


class InvestigationIdempotencyRecord(Base, UUIDPrimaryKey, TimestampMixin):
    """Idempotency state owned exclusively by the AI Investigation Service."""

    __tablename__ = "investigation_idempotency_records"

    idempotency_key: Mapped[str] = mapped_column(String(512), nullable=False)
    operation_type: Mapped[str] = mapped_column(String(100), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    execution_status: Mapped[InvestigationIdempotencyStatus] = mapped_column(
        Enum(InvestigationIdempotencyStatus, name="investigation_idempotency_status"),
        nullable=False,
        default=InvestigationIdempotencyStatus.PROCESSING,
    )
    result_reference: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    attempt_reference: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    result_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            "operation_type",
            name="uq_investigation_idempotency_key_operation_type",
        ),
        Index(
            "ix_investigation_idempotency_key_operation",
            "idempotency_key",
            "operation_type",
        ),
    )


class Investigation(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores AI investigation findings and recommendations.

    Owned by: AI Investigation Service
    """

    __tablename__ = "investigations"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id"), nullable=False
    )
    provider_name: Mapped[str] = mapped_column(String(100), nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    probable_root_cause: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    findings: Mapped[list | None] = mapped_column(JSON, nullable=True)
    recommendations: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Full validated output fields needed to retrieve findings independently
    # of the idempotency response snapshot. Nullable for legacy rows only.
    relevant_files: Mapped[list | None] = mapped_column(JSON, nullable=True)
    potential_risks: Mapped[list | None] = mapped_column(JSON, nullable=True)
    missing_information: Mapped[list | None] = mapped_column(JSON, nullable=True)
    requires_human_review: Mapped[bool | None] = mapped_column(nullable=True)
    source_revision: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Prompt version for traceability (design.md §8.7)
    prompt_version: Mapped[str | None] = mapped_column(String(50), nullable=True)


class InvestigationAttempt(Base, UUIDPrimaryKey, TimestampMixin):
    """Durable provider attempt record owned by the AI Investigation Service."""

    __tablename__ = "investigation_attempts"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id"), nullable=False, index=True
    )
    idempotency_record_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("investigation_idempotency_records.id"), nullable=True, index=True
    )
    status: Mapped[InvestigationAttemptStatus] = mapped_column(
        Enum(InvestigationAttemptStatus, name="investigation_attempt_status"),
        nullable=False,
        default=InvestigationAttemptStatus.PROCESSING,
    )
    provider_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("investigations.id"), nullable=True, unique=True
    )
    failure_category: Mapped[InvestigationFailureCategory | None] = mapped_column(
        Enum(InvestigationFailureCategory, name="investigation_failure_category"),
        nullable=True,
    )
    failure_message: Mapped[str | None] = mapped_column(String(160), nullable=True)
    started_at: Mapped[datetime] = mapped_column(nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(nullable=True)
