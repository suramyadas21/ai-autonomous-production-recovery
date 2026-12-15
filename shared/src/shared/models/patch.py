"""Patch-related enums (design.md §4.5, architecture-design.md §4.5)."""

from enum import Enum


class GenerationStatus(str, Enum):
    """Patch generation status values."""

    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class PatchStatus(str, Enum):
    """Overall patch proposal status."""

    GENERATING = "GENERATING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    PROPOSED = "PROPOSED"  # Legacy persisted value; new proposals use AWAITING_APPROVAL.
    VALIDATED = "VALIDATED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    APPLIED = "APPLIED"
    SUPERSEDED = "SUPERSEDED"
    FAILED = "FAILED"
