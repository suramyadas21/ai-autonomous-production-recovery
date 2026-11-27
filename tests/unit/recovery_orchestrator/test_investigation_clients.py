"""Unit tests for authenticated AI Investigation service clients."""

from __future__ import annotations

import json

import httpx
import pytest

from recovery_orchestrator.clients.ai_investigation import (
    AIInvestigationClient,
    AIInvestigationClientError,
    InvestigationRequestBody,
)
from recovery_orchestrator.clients.core_api import (
    CoreAPIClient,
    CoreAPIClientError,
    CoreAPIIncidentNotFoundError,
)


def core_incident_payload() -> dict:
    return {
        "incident_id": "incident-123",
        "application_name": "sample-app",
        "environment": "local",
        "error_type": "rendering_failure",
        "error_message": "Page failed to render",
        "source": "frontend",
        "status": "DETECTED",
        "execution_mode": "HUMAN_APPROVED",
        "correlation_id": "stored-correlation",
        "evidence": [
            {
                "evidence_type": "log",
                "evidence_reference": "console",
                "evidence_metadata": {"route": "/dashboard"},
            }
        ],
        "created_at": "2026-11-25T00:00:00Z",
        "updated_at": "2026-11-25T00:00:00Z",
        "request_id": "core-request",
    }


def investigation_result_payload() -> dict:
    return {
        "investigation_id": "investigation-123",
        "incident_id": "incident-123",
        "probable_root_cause": "Unable to determine a definitive root cause",
        "confidence": 0.5,
        "findings": ["No definitive cause found"],
        "recommended_actions": ["Collect additional evidence"],
        "relevant_files": [],
        "potential_risks": ["Insufficient evidence"],
        "missing_information": [],
        "requires_human_review": True,
        "provider_name": "mock",
        "model_name": "deterministic-mock-v1",
        "prompt_version": "mock-investigation-v1",
        "request_id": "request-123",
        "correlation_id": "correlation-123",
    }


@pytest.mark.asyncio
async def test_core_api_client_authenticates_and_forwards_request_context():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/incidents/incident-123"
        assert request.headers["authorization"] == "Bearer core-service-key"
        assert request.headers["x-request-id"] == "request-123"
        assert request.headers["x-correlation-id"] == "correlation-123"
        return httpx.Response(200, json=core_incident_payload())

    client = CoreAPIClient(
        base_url="http://core-api",
        service_credential="core-service-key:operator",
        transport=httpx.MockTransport(handler),
    )

    result = await client.get_incident(
        "incident-123", request_id="request-123", correlation_id="correlation-123"
    )

    assert result.incident_id == "incident-123"
    assert result.evidence[0].evidence_metadata == {"route": "/dashboard"}


@pytest.mark.asyncio
async def test_core_api_client_maps_not_found_and_invalid_responses_safely():
    not_found = CoreAPIClient(
        base_url="http://core-api",
        service_credential="core-service-key:operator",
        transport=httpx.MockTransport(lambda request: httpx.Response(404)),
    )
    with pytest.raises(CoreAPIIncidentNotFoundError, match="Incident not found"):
        await not_found.get_incident(
            "incident-123", request_id="request", correlation_id="correlation"
        )

    invalid = CoreAPIClient(
        base_url="http://core-api",
        service_credential="core-service-key:operator",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"secret": "raw"})),
    )
    with pytest.raises(CoreAPIClientError, match="invalid incident response"):
        await invalid.get_incident(
            "incident-123", request_id="request", correlation_id="correlation"
        )


@pytest.mark.asyncio
async def test_ai_investigation_client_sends_contract_and_authentication_headers():
    body = InvestigationRequestBody(
        application_name="sample-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Page failed to render",
        source="frontend",
        evidence=[
            {
                "evidence_type": "log",
                "evidence_reference": "console",
                "evidence_metadata": {"route": "/dashboard"},
            }
        ],
        source_revision="revision-1",
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/incidents/incident-123/investigations"
        assert request.headers["authorization"] == "Bearer ai-service-key"
        assert request.headers["x-request-id"] == "request-123"
        assert request.headers["x-correlation-id"] == "correlation-123"
        assert request.headers["idempotency-key"] == "logical-attempt-1"
        assert json.loads(request.content) == body.model_dump(mode="json")
        return httpx.Response(200, json=investigation_result_payload())

    client = AIInvestigationClient(
        base_url="http://ai-investigation",
        service_key="ai-service-key",
        transport=httpx.MockTransport(handler),
    )

    result = await client.investigate(
        "incident-123",
        body,
        request_id="request-123",
        correlation_id="correlation-123",
        idempotency_key="logical-attempt-1",
    )

    assert result.investigation_id == "investigation-123"
    assert result.provider_name == "mock"
    assert result.correlation_id == "correlation-123"


@pytest.mark.asyncio
async def test_ai_investigation_client_returns_safe_service_errors():
    client = AIInvestigationClient(
        base_url="http://ai-investigation",
        service_key="ai-service-key",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                503,
                json={"error": {"message": "provider-key=secret-value"}},
            )
        ),
    )
    body = InvestigationRequestBody(
        application_name="sample-app",
        environment="local",
        error_type="failure",
        error_message="failed",
        source="frontend",
        evidence=[],
    )

    with pytest.raises(AIInvestigationClientError) as exc:
        await client.investigate(
            "incident-123",
            body,
            request_id="request",
            correlation_id="correlation",
            idempotency_key="attempt-1",
        )

    assert exc.value.status_code == 503
    assert exc.value.safe_message == "AI provider unavailable"
    assert "secret-value" not in str(exc.value)
