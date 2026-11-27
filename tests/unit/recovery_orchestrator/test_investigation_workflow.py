"""Runtime API tests for the Orchestrator investigation entry point."""

from __future__ import annotations

import httpx
import pytest
from httpx import ASGITransport

from recovery_orchestrator.clients.ai_investigation import (
    AIInvestigationClientError,
    InvestigationResult,
)
from recovery_orchestrator.clients.core_api import CoreAPIEvidence, CoreAPIIncident
from recovery_orchestrator.main import app
from shared.config import get_settings

INCIDENT_ID = "9a000000-0000-4000-8000-000000000001"
DISPATCH_KEY = "test-core-to-orchestrator-key"


def _result(**context) -> InvestigationResult:
    return InvestigationResult(
        investigation_id="investigation-123",
        incident_id=INCIDENT_ID,
        probable_root_cause="A rendering error occurred",
        confidence=0.8,
        findings=["Dashboard render failed"],
        recommended_actions=["Inspect the render path"],
        relevant_files=[],
        potential_risks=[],
        missing_information=[],
        requires_human_review=True,
        provider_name="mock",
        model_name="deterministic-mock-v1",
        prompt_version="mock-investigation-v1",
        request_id=context["request_id"],
        correlation_id=context["correlation_id"],
    )


class FakeCoreClient:
    def __init__(self, **kwargs):
        self.calls = []

    async def get_incident(self, incident_id, *, request_id, correlation_id):
        self.calls.append((incident_id, request_id, correlation_id))
        return CoreAPIIncident(
            incident_id=INCIDENT_ID,
            application_name="demo-app",
            environment="test",
            error_type="rendering_failure",
            error_message="Dashboard failed",
            source="frontend",
            evidence=[
                CoreAPIEvidence(
                    evidence_type="log",
                    evidence_reference="console",
                    evidence_metadata={"route": "/dashboard"},
                )
            ],
        )


class FakeAIClient:
    def __init__(self, *, error=None, **kwargs):
        self.calls = []
        self.error = error

    async def investigate(self, incident_id, body, **context):
        self.calls.append((incident_id, body, context))
        if self.error:
            raise self.error
        return _result(**context)


@pytest.fixture(autouse=True)
def dispatch_settings(monkeypatch):
    monkeypatch.setenv("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", DISPATCH_KEY)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_runtime_workflow_invokes_dispatch_and_forwards_context(monkeypatch):
    import recovery_orchestrator.investigation_dispatch as dispatch_module

    core = FakeCoreClient()
    ai = FakeAIClient()
    monkeypatch.setattr(dispatch_module, "CoreAPIClient", lambda **kwargs: core)
    monkeypatch.setattr(dispatch_module, "AIInvestigationClient", lambda **kwargs: ai)

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://orchestrator"
    ) as client:
        response = await client.post(
            f"/api/v1/incidents/{INCIDENT_ID}/investigations",
            headers={
                "Authorization": f"Bearer {DISPATCH_KEY}",
                "Idempotency-Key": "workflow-attempt-1",
                "X-Request-ID": "workflow-request-1",
                "X-Correlation-ID": "workflow-correlation-1",
            },
            json={"source_revision": "revision-1"},
        )

    assert response.status_code == 200
    assert core.calls == [(INCIDENT_ID, "workflow-request-1", "workflow-correlation-1")]
    dispatched_id, body, context = ai.calls[0]
    assert dispatched_id == INCIDENT_ID
    assert body.evidence[0].evidence_metadata == {"route": "/dashboard"}
    assert body.source_revision == "revision-1"
    assert context == {
        "request_id": "workflow-request-1",
        "correlation_id": "workflow-correlation-1",
        "idempotency_key": "workflow-attempt-1",
    }
    assert response.json()["investigation_id"] == "investigation-123"
    assert response.headers["x-request-id"] == "workflow-request-1"
    assert response.headers["x-correlation-id"] == "workflow-correlation-1"


@pytest.mark.asyncio
async def test_runtime_workflow_returns_safe_dispatch_failure(monkeypatch):
    import recovery_orchestrator.investigation_dispatch as dispatch_module

    core = FakeCoreClient()
    ai = FakeAIClient(
        error=AIInvestigationClientError(
            503,
            "AI provider unavailable",
        )
    )
    monkeypatch.setattr(dispatch_module, "CoreAPIClient", lambda **kwargs: core)
    monkeypatch.setattr(dispatch_module, "AIInvestigationClient", lambda **kwargs: ai)

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://orchestrator"
    ) as client:
        response = await client.post(
            f"/api/v1/incidents/{INCIDENT_ID}/investigations",
            headers={
                "Authorization": f"Bearer {DISPATCH_KEY}",
                "Idempotency-Key": "workflow-attempt-2",
                "X-Request-ID": "failure-request",
                "X-Correlation-ID": "failure-correlation",
            },
            json={},
        )

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "INVESTIGATION_DEPENDENCY_UNAVAILABLE",
            "message": "AI provider unavailable",
        },
        "request_id": "failure-request",
        "correlation_id": "failure-correlation",
    }
    assert "credential" not in response.text.lower()
    assert "raw evidence" not in response.text.lower()


@pytest.mark.asyncio
async def test_runtime_workflow_requires_service_authentication():
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://orchestrator"
    ) as client:
        response = await client.post(
            f"/api/v1/incidents/{INCIDENT_ID}/investigations",
            headers={"Idempotency-Key": "workflow-attempt-3"},
            json={},
        )

    assert response.status_code == 401
    assert "credential" not in response.text.lower()
