"""Core API Pydantic schemas — request and response contracts.

All schemas follow the contracts defined in:
  architecture-design.md §4.3 (incident creation)
  design.md §4.2 (incident APIs)
  design.md §4.9 (standard error response)

No secrets, credentials or internal stack traces are exposed in responses.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator


# ── Incident request ──────────────────────────────────────────────────────────

class CreateIncidentRequest(BaseModel):
    """POST /api/v1/incidents request body.

    architecture-design.md §4.3.
    """

    application_name: str = Field(..., min_length=1, max_length=255)
    environment: str = Field(..., min_length=1, max_length=100)
    error_type: str = Field(..., min_length=1, max_length=255)
    error_message: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1, max_length=50)
    evidence: dict[str, Any] | None = Field(default=None)

    @field_validator("source")
    @classmethod
    def validate_source(cls, v: str) -> str:
        allowed = {"frontend", "backend", "infrastructure", "manual"}
        if v.lower() not in allowed:
            raise ValueError(f"source must be one of {sorted(allowed)}")
        return v.lower()


# ── Incident responses ────────────────────────────────────────────────────────

class CreateIncidentResponse(BaseModel):
    """POST /api/v1/incidents response body.

    architecture-design.md §4.3.
    """

    incident_id: str
    status: str
    message: str
    request_id: str
    correlation_id: str


class IncidentStatusResponse(BaseModel):
    """GET /api/v1/incidents/{id}/status response body."""

    incident_id: str
    status: str
    request_id: str
    correlation_id: str


class IncidentEvidenceResponse(BaseModel):
    """One persisted evidence item exposed through the Core API contract."""

    evidence_type: str
    evidence_reference: str
    evidence_metadata: dict[str, Any] | None = None


class IncidentDetailResponse(BaseModel):
    """GET /api/v1/incidents/{id} response body."""

    incident_id: str
    application_name: str
    environment: str
    error_type: str
    error_message: str
    source: str
    status: str
    execution_mode: str
    correlation_id: str | None
    evidence: list[IncidentEvidenceResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    request_id: str


class IncidentListItem(BaseModel):
    """Single item in the incident list response."""

    incident_id: str
    application_name: str
    environment: str
    error_type: str
    status: str
    created_at: datetime


class IncidentListResponse(BaseModel):
    """GET /api/v1/incidents response body."""

    incidents: list[IncidentListItem]
    total: int
    request_id: str


# ── Standard error response ───────────────────────────────────────────────────

class ErrorDetail(BaseModel):
    """Error detail wrapper.

    architecture-design.md §4.9.
    """

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Standard error response.

    architecture-design.md §4.9: contains error.code, error.message,
    request_id, correlation_id. Never exposes secrets or stack traces.
    """

    error: ErrorDetail
    request_id: str
    correlation_id: str
