"""Unit tests for Core API Pydantic schemas.

Verifies request validation, field constraints and the standard error
response structure. No database connection required.

Task 3.3, 3.6.
See design.md §4.3, §4.9.
"""

import pytest
from pydantic import ValidationError

from core_api.schemas import (
    CreateIncidentRequest,
    CreateIncidentResponse,
    ErrorDetail,
    ErrorResponse,
    IncidentDetailResponse,
    IncidentStatusResponse,
)


# ── CreateIncidentRequest ─────────────────────────────────────────────────────

def test_create_incident_request_valid_minimal():
    """Accept a minimal valid incident request."""
    req = CreateIncidentRequest(
        application_name="demo-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Application failed to render",
        source="frontend",
    )
    assert req.application_name == "demo-app"
    assert req.evidence is None


def test_create_incident_request_valid_with_evidence():
    """Accept a request including optional evidence."""
    req = CreateIncidentRequest(
        application_name="demo-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Application failed to render",
        source="frontend",
        evidence={"route": "/dashboard", "timestamp": "2026-11-07T10:00:00Z"},
    )
    assert req.evidence == {"route": "/dashboard", "timestamp": "2026-11-07T10:00:00Z"}


def test_create_incident_request_source_normalised_to_lowercase():
    """Source is normalised to lowercase."""
    req = CreateIncidentRequest(
        application_name="app",
        environment="local",
        error_type="type",
        error_message="msg",
        source="Frontend",
    )
    assert req.source == "frontend"


def test_create_incident_request_invalid_source():
    """Reject an unsupported source value."""
    with pytest.raises(ValidationError) as exc:
        CreateIncidentRequest(
            application_name="app",
            environment="local",
            error_type="type",
            error_message="msg",
            source="unknown_source",
        )
    assert "source" in str(exc.value).lower()


def test_create_incident_request_missing_required_field():
    """Reject a request missing a required field."""
    with pytest.raises(ValidationError):
        CreateIncidentRequest(
            environment="local",
            error_type="type",
            error_message="msg",
            source="frontend",
            # application_name omitted
        )


def test_create_incident_request_empty_application_name():
    """Reject an empty application_name (min_length=1)."""
    with pytest.raises(ValidationError):
        CreateIncidentRequest(
            application_name="",
            environment="local",
            error_type="type",
            error_message="msg",
            source="frontend",
        )


def test_create_incident_request_all_sources_accepted():
    """All four approved source values are accepted."""
    for src in ("frontend", "backend", "infrastructure", "manual"):
        req = CreateIncidentRequest(
            application_name="app",
            environment="local",
            error_type="type",
            error_message="msg",
            source=src,
        )
        assert req.source == src


# ── ErrorResponse ─────────────────────────────────────────────────────────────

def test_error_response_structure():
    """ErrorResponse matches the architecture-design.md §4.9 contract."""
    resp = ErrorResponse(
        error=ErrorDetail(code="NOT_FOUND", message="Incident not found"),
        request_id="req-123",
        correlation_id="corr-456",
    )
    assert resp.error.code == "NOT_FOUND"
    assert resp.error.message == "Incident not found"
    assert resp.request_id == "req-123"
    assert resp.correlation_id == "corr-456"


def test_error_response_serialises_correctly():
    """ErrorResponse serialises to the approved JSON shape."""
    resp = ErrorResponse(
        error=ErrorDetail(code="VALIDATION_ERROR", message="Bad input"),
        request_id="r1",
        correlation_id="c1",
    )
    data = resp.model_dump()
    assert "error" in data
    assert data["error"]["code"] == "VALIDATION_ERROR"
    assert "request_id" in data
    assert "correlation_id" in data
