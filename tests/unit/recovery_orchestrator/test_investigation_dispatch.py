"""Tests for the narrow investigation dispatch capability."""

from __future__ import annotations

import pytest

from recovery_orchestrator.clients.ai_investigation import (
    AIInvestigationClientError,
    InvestigationResult,
)
from recovery_orchestrator.clients.core_api import (
    CoreAPIClientError,
    CoreAPIIncident,
    CoreAPIIncidentNotFoundError,
    CoreAPIEvidence,
)
from recovery_orchestrator.investigation_dispatch import (
    InvestigationDispatchError,
    dispatch_investigation,
)


def sample_incident() -> CoreAPIIncident:
    return CoreAPIIncident(
        incident_id="incident-123",
        application_name="sample-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Page failed to render",
        source="frontend",
        correlation_id="persisted-correlation",
        evidence=[
            CoreAPIEvidence(
                evidence_type="log",
                evidence_reference="console",
                evidence_metadata={"route": "/dashboard"},
            )
        ],
    )


def sample_result() -> InvestigationResult:
    return InvestigationResult(
        investigation_id="investigation-123",
        incident_id="incident-123",
        probable_root_cause="Unable to determine a definitive root cause",
        confidence=0.5,
        findings=["No definitive cause found"],
        recommended_actions=["Collect additional evidence"],
        relevant_files=[],
        potential_risks=["Insufficient evidence"],
        missing_information=[],
        requires_human_review=True,
        provider_name="mock",
        model_name="deterministic-mock-v1",
        prompt_version="mock-investigation-v1",
        request_id="request-123",
        correlation_id="correlation-123",
    )


class FakeCoreAPIClient:
    def __init__(self, incident=None, error=None):
        self.incident = incident or sample_incident()
        self.error = error
        self.calls = []

    async def get_incident(self, incident_id, *, request_id, correlation_id):
        self.calls.append((incident_id, request_id, correlation_id))
        if self.error:
            raise self.error
        return self.incident


class FakeAIInvestigationClient:
    def __init__(self, result=None, error=None):
        self.result = result or sample_result()
        self.error = error
        self.calls = []

    async def investigate(self, incident_id, body, **kwargs):
        self.calls.append((incident_id, body, kwargs))
        if self.error:
            raise self.error
        return self.result


@pytest.mark.asyncio
async def test_dispatch_maps_core_api_evidence_and_propagates_request_context():
    core = FakeCoreAPIClient()
    ai = FakeAIInvestigationClient()

    result = await dispatch_investigation(
        "incident-123",
        source_revision="revision-1",
        request_id="request-123",
        correlation_id="correlation-123",
        idempotency_key="logical-attempt-1",
        core_api_client=core,
        ai_investigation_client=ai,
    )

    assert core.calls == [("incident-123", "request-123", "correlation-123")]
    dispatched_id, body, headers = ai.calls[0]
    assert dispatched_id == "incident-123"
    assert body.application_name == "sample-app"
    assert body.source_revision == "revision-1"
    assert body.evidence[0].evidence_metadata == {"route": "/dashboard"}
    assert headers == {
        "request_id": "request-123",
        "correlation_id": "correlation-123",
        "idempotency_key": "logical-attempt-1",
    }
    assert result.investigation_id == "investigation-123"


@pytest.mark.asyncio
async def test_dispatch_maps_core_api_and_ai_failures_to_safe_errors():
    with pytest.raises(InvestigationDispatchError) as missing:
        await dispatch_investigation(
            "incident-123",
            source_revision=None,
            request_id="request",
            correlation_id="correlation",
            idempotency_key="attempt",
            core_api_client=FakeCoreAPIClient(error=CoreAPIIncidentNotFoundError("raw")),
            ai_investigation_client=FakeAIInvestigationClient(),
        )
    assert missing.value.status_code == 404
    assert missing.value.safe_message == "Incident not found"

    with pytest.raises(InvestigationDispatchError) as source_error:
        await dispatch_investigation(
            "incident-123",
            source_revision=None,
            request_id="request",
            correlation_id="correlation",
            idempotency_key="attempt",
            core_api_client=FakeCoreAPIClient(error=CoreAPIClientError("credential=secret")),
            ai_investigation_client=FakeAIInvestigationClient(),
        )
    assert source_error.value.status_code == 503
    assert source_error.value.safe_message == "Incident source unavailable"
    assert "secret" not in str(source_error.value)

    with pytest.raises(InvestigationDispatchError) as provider_error:
        await dispatch_investigation(
            "incident-123",
            source_revision=None,
            request_id="request",
            correlation_id="correlation",
            idempotency_key="attempt",
            core_api_client=FakeCoreAPIClient(),
            ai_investigation_client=FakeAIInvestigationClient(
                error=AIInvestigationClientError(503, "AI provider unavailable")
            ),
        )
    assert provider_error.value.status_code == 503
    assert provider_error.value.safe_message == "AI provider unavailable"


@pytest.mark.asyncio
async def test_dispatch_rejects_mismatched_core_api_incident_id():
    incident = sample_incident().model_copy(update={"incident_id": "other-incident"})
    ai = FakeAIInvestigationClient()

    with pytest.raises(InvestigationDispatchError, match="mismatched incident"):
        await dispatch_investigation(
            "incident-123",
            source_revision=None,
            request_id="request",
            correlation_id="correlation",
            idempotency_key="attempt",
            core_api_client=FakeCoreAPIClient(incident=incident),
            ai_investigation_client=ai,
        )

    assert not ai.calls
