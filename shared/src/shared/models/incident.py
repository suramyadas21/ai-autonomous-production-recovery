"""Incident-related enums (design.md §4.3, architecture-design.md §4.3)."""

from enum import Enum


class IncidentSource(str, Enum):
    """Where the incident was detected."""

    FRONTEND = "frontend"
    BACKEND = "backend"
    INFRASTRUCTURE = "infrastructure"
    MANUAL = "manual"


class ApprovalDecision(str, Enum):
    """Approval decision values (design.md §4.7)."""

    APPROVE = "APPROVE"
    REJECT = "REJECT"
