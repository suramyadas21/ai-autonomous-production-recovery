"""Workflow state and transition enums shared across services.

Derived from docs/architecture-design.md §3.4.1 and design.md §3.4.
"""

from enum import Enum


class WorkflowState(str, Enum):
    """All 20 approved workflow states."""

    DETECTED = "DETECTED"
    CREATED = "CREATED"
    INVESTIGATING = "INVESTIGATING"
    INVESTIGATION_COMPLETED = "INVESTIGATION_COMPLETED"
    PATCH_PREPARING = "PATCH_PREPARING"
    PATCH_READY = "PATCH_READY"
    VALIDATING = "VALIDATING"
    VALIDATION_PASSED = "VALIDATION_PASSED"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    POLICY_BLOCKED = "POLICY_BLOCKED"
    APPLYING = "APPLYING"
    VERIFYING = "VERIFYING"
    RECOVERED = "RECOVERED"
    ROLLBACK_IN_PROGRESS = "ROLLBACK_IN_PROGRESS"
    ROLLED_BACK = "ROLLED_BACK"
    FAILED = "FAILED"
    REPORTED = "REPORTED"


class ExecutionMode(str, Enum):
    """Operating modes."""

    HUMAN_APPROVED = "HUMAN_APPROVED"
    AUTONOMOUS = "AUTONOMOUS"


class RiskLevel(str, Enum):
    """Risk classification levels (design.md §11.2)."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"
    PROHIBITED = "PROHIBITED"
    UNCERTAIN = "UNCERTAIN"
