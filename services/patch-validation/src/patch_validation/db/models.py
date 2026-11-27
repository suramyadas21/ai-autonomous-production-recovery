"""Patch and Validation Service owned tables: PatchProposal, ValidationRun.

Data ownership: Patch and Validation Service — Patch versions, patch-generation
metadata and validation results.
No other service may directly access these tables.

ValidationRun.failure_category supports only SUBSTANTIVE and INFRASTRUCTURE_TRANSIENT.
VALIDATION_INFRASTRUCTURE_EXHAUSTED is never placed on a ValidationRun — it is
an Orchestrator-level determination recorded on IncidentReport.

See architecture-design.md §13.4, §5.4, design.md §5.2.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import (
    CheckConstraint,
    Enum,
    Float,
    ForeignKey,
    Index,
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
from shared.models.patch import GenerationStatus, PatchStatus
from shared.models.validation import ValidationFailureCategory, ValidationStatus


class PatchIdempotencyStatus(str, PyEnum):
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class PatchGenerationIdempotencyRecord(Base, UUIDPrimaryKey, TimestampMixin):
    """Patch and Validation-owned idempotency state for generation requests."""

    __tablename__ = "patch_generation_idempotency_records"

    idempotency_key: Mapped[str] = mapped_column(String(512), nullable=False)
    operation_type: Mapped[str] = mapped_column(String(100), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    execution_status: Mapped[PatchIdempotencyStatus] = mapped_column(
        Enum(PatchIdempotencyStatus, name="patch_generation_idempotency_status"),
        nullable=False,
        default=PatchIdempotencyStatus.PROCESSING,
    )
    result_reference: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("patch_proposals.id"), nullable=True
    )
    attempt_reference: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("patch_proposals.id"), nullable=True
    )
    result_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    claim_token: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        nullable=False,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    processing_lease_expires_at: Mapped[datetime | None] = mapped_column(
        nullable=True, index=True
    )
    result_expires_at: Mapped[datetime | None] = mapped_column(
        nullable=True, index=True
    )

    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            "operation_type",
            name="uq_patch_generation_idempotency_key_operation_type",
        ),
        Index(
            "ix_patch_generation_idempotency_key_operation",
            "idempotency_key",
            "operation_type",
        ),
    )


class PatchProposal(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores proposed changes, patch versions, descriptions, and risk information.

    Owned by: Patch and Validation Service
    """

    __tablename__ = "patch_proposals"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id"), nullable=False
    )
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("investigations.id"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source_revision: Mapped[str] = mapped_column(String(255), nullable=False)
    # Exact path allowlist supplied to patch generation; never source contents.
    # Nullable only for historical proposals that predate Task 6.
    permitted_paths: Mapped[list | None] = mapped_column(JSON, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    patch_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    patch_storage_reference: Mapped[str | None] = mapped_column(String(500), nullable=True)

    generation_status: Mapped[GenerationStatus] = mapped_column(
        Enum(GenerationStatus, name="generation_status"),
        nullable=False,
        default=GenerationStatus.PENDING,
    )
    risk_level: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[PatchStatus] = mapped_column(
        Enum(PatchStatus, name="patch_status"),
        nullable=False,
        default=PatchStatus.GENERATING,
    )

    # Provider metadata for traceability
    provider_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Parent version link for immutable version history (architecture-design.md §12.8)
    parent_patch_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("patch_proposals.id"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("incident_id", "version", name="uq_patch_incident_version"),
    )


class ValidationRun(Base, UUIDPrimaryKey, TimestampMixin):
    """Stores validation execution results and test evidence.

    Owned by: Patch and Validation Service

    failure_category is set by the Patch and Validation Service only.
    Only SUBSTANTIVE and INFRASTRUCTURE_TRANSIENT are valid values.
    VALIDATION_INFRASTRUCTURE_EXHAUSTED is NOT a valid value for this column.
    """

    __tablename__ = "validation_runs"

    patch_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("patch_proposals.id"), nullable=False
    )
    patch_version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_revision: Mapped[str] = mapped_column(String(255), nullable=False)
    # Fingerprint of the immutable proposal content evaluated by this run.
    # Nullable for historical runs created before Task 6.
    patch_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)

    validation_status: Mapped[ValidationStatus] = mapped_column(
        Enum(ValidationStatus, name="validation_status"),
        nullable=False,
    )

    # failure_category: only SUBSTANTIVE or INFRASTRUCTURE_TRANSIENT
    # Set by Patch and Validation Service, never VALIDATION_INFRASTRUCTURE_EXHAUSTED
    failure_category: Mapped[ValidationFailureCategory | None] = mapped_column(
        Enum(ValidationFailureCategory, name="validation_failure_category"),
        nullable=True,
    )

    unit_test_results: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    integration_test_results: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    contract_test_results: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    security_check_results: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    failure_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(nullable=True)

    # Abandoned reason for T-39 infrastructure transients
    abandoned_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)

    patch: Mapped["PatchProposal"] = relationship(backref="validation_runs")

    __table_args__ = (
        # Enforce: failure_category must be null when status is PASSED
        CheckConstraint(
            "validation_status != 'PASSED' OR failure_category IS NULL",
            name="ck_validation_passed_no_failure_category",
        ),
    )
