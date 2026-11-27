"""Validation status and failure category enums.

ValidationRun.failure_category is set by the Patch and Validation Service only.
VALIDATION_INFRASTRUCTURE_EXHAUSTED is never placed on a ValidationRun — it is
an Orchestrator-level determination recorded on the IncidentReport.

See design.md §5.2 and architecture-design.md §5.4.
"""

from enum import Enum


class ValidationStatus(str, Enum):
    """Validation run status values."""

    PASSED = "PASSED"
    FAILED = "FAILED"
    ABANDONED = "ABANDONED"


class ValidationFailureCategory(str, Enum):
    """Failure categories set by the Patch and Validation Service.

    Only SUBSTANTIVE and INFRASTRUCTURE_TRANSIENT are valid for ValidationRun.
    VALIDATION_INFRASTRUCTURE_EXHAUSTED is excluded — it is an Orchestrator-level
    determination recorded on IncidentReport, not on a ValidationRun.
    """

    SUBSTANTIVE = "SUBSTANTIVE"
    INFRASTRUCTURE_TRANSIENT = "INFRASTRUCTURE_TRANSIENT"


class ReportFailureCategory(str, Enum):
    """Failure categories for IncidentReport.

    Scoped to validation-related terminal failures only.
    null (None) applies to successful recovery, authorized operator closures,
    and non-validation FAILED paths (investigation exhaustion, patch-generation
    exhaustion, rollback failure, recovery limit exhaustion).
    """

    SUBSTANTIVE = "SUBSTANTIVE"
    VALIDATION_INFRASTRUCTURE_EXHAUSTED = "VALIDATION_INFRASTRUCTURE_EXHAUSTED"
