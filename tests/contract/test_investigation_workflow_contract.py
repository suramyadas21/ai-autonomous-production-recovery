"""Combined Core API to Orchestrator to AI Investigation workflow test."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from ai_investigation.main import app as ai_investigation_app
from ai_investigation.providers.mock import MockAIProvider, MockProviderConfig
from ai_investigation.routers import _get_session as ai_get_session
from core_api.main import app as core_api_app
import core_api.routers.workflows as core_workflows
from core_api.clients.recovery_orchestrator import (
    RecoveryOrchestratorClient as RealCoreOrchestratorClient,
)
from recovery_orchestrator.clients.ai_investigation import (
    AIInvestigationClient as RealAIInvestigationClient,
)
from recovery_orchestrator.clients.core_api import CoreAPIClient as RealCoreAPIClient
from recovery_orchestrator.main import app as recovery_orchestrator_app
from shared.config import get_settings

CORE_SERVICE_KEY = "contract-test-operator-key"
AI_SERVICE_KEY = "workflow-contract-ai-key"
ORCHESTRATOR_WORKFLOW_KEY = "workflow-contract-caller-key"
CORE_API_BASE_URL = "http://core-api.test"
AI_INVESTIGATION_BASE_URL = "http://ai-investigation.test"


@pytest.mark.asyncio
async def test_core_orchestrator_ai_investigation_workflow_contract(
    api_client: httpx.AsyncClient,
    test_db_session: AsyncSession,
    monkeypatch,
):
    """Exercise real service apps, clients and dispatch using in-process ASGI."""

    monkeypatch.setenv(
        "CORE_API_KEY_RECOVERY_ORCHESTRATOR", f"{CORE_SERVICE_KEY}:operator"
    )
    monkeypatch.setenv("AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR", AI_SERVICE_KEY)
    monkeypatch.setenv(
        "RECOVERY_ORCHESTRATOR_DISPATCH_KEY", ORCHESTRATOR_WORKFLOW_KEY
    )
    monkeypatch.setenv("AI_PROVIDER", "mock")
    get_settings.cache_clear()

    async def override_ai_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
        yield test_db_session

    ai_investigation_app.dependency_overrides[ai_get_session] = override_ai_session

    import ai_investigation.routers as ai_routers
    import recovery_orchestrator.investigation_dispatch as dispatch_module

    tracked_providers: list[MockAIProvider] = []
    fixture_path = (
        Path(__file__).resolve().parents[2]
        / "demo"
        / "sample-react-app"
        / "investigation-findings.json"
    )

    def create_tracked_mock_provider(_settings):
        provider = MockAIProvider(
            MockProviderConfig(demo_output_file=str(fixture_path))
        )
        tracked_providers.append(provider)
        return provider

    monkeypatch.setattr(
        ai_routers, "create_investigation_provider", create_tracked_mock_provider
    )
    monkeypatch.setattr(
        dispatch_module,
        "CoreAPIClient",
        lambda **kwargs: RealCoreAPIClient(
            base_url=CORE_API_BASE_URL,
            service_credential=f"{CORE_SERVICE_KEY}:operator",
            transport=ASGITransport(app=core_api_app),
        ),
    )
    monkeypatch.setattr(
        dispatch_module,
        "AIInvestigationClient",
        lambda **kwargs: RealAIInvestigationClient(
            base_url=AI_INVESTIGATION_BASE_URL,
            service_key=AI_SERVICE_KEY,
            transport=ASGITransport(app=ai_investigation_app),
        ),
    )
    monkeypatch.setattr(
        core_workflows,
        "RecoveryOrchestratorClient",
        lambda **kwargs: RealCoreOrchestratorClient(
            **kwargs, transport=ASGITransport(app=recovery_orchestrator_app)
        ),
    )

    try:
        create_response = await api_client.post(
            "/api/v1/incidents",
            headers={
                "Authorization": f"Bearer {CORE_SERVICE_KEY}",
                "Idempotency-Key": "workflow-create-incident-1",
                "X-Request-ID": "incident-create-request",
                "X-Correlation-ID": "incident-create-correlation",
            },
            json={
                "application_name": "demo-web-app",
                "environment": "test",
                "error_type": "rendering_failure",
                "error_message": "Dashboard failed to render",
                "source": "frontend",
                "evidence": {
                    "component": "Dashboard",
                    "trigger": "null API response on initial render",
                    "affected_version": "1.0.0",
                },
            },
        )
        assert create_response.status_code == 201
        incident_id = create_response.json()["incident_id"]

        workflow_headers = {
            "Authorization": f"Bearer {CORE_SERVICE_KEY}",
            "Idempotency-Key": "workflow-investigation-attempt-1",
            "X-Request-ID": "workflow-request-77",
            "X-Correlation-ID": "workflow-correlation-77",
        }
        workflow_response = await api_client.post(
            f"/api/v1/incidents/{incident_id}/investigations",
            headers=workflow_headers,
            json={"source_revision": "revision-workflow-1"},
        )

        assert workflow_response.status_code == 200, workflow_response.text
        findings = workflow_response.json()
        assert findings["incident_id"] == incident_id
        assert findings["provider_name"] == "mock"
        assert "Missing null/undefined guards" in findings["probable_root_cause"]
        assert findings["probable_root_cause"]
        assert findings["findings"]
        assert findings["recommended_actions"]
        assert findings["request_id"] == "workflow-request-77"
        assert findings["correlation_id"] == "workflow-correlation-77"
        assert workflow_response.headers["x-request-id"] == "workflow-request-77"
        assert workflow_response.headers["x-correlation-id"] == "workflow-correlation-77"

        replay_response = await api_client.post(
            f"/api/v1/incidents/{incident_id}/investigations",
            headers=workflow_headers,
            json={"source_revision": "revision-workflow-1"},
        )
        assert replay_response.status_code == 200
        assert replay_response.json()["investigation_id"] == findings["investigation_id"]

        missing_response = await api_client.post(
            "/api/v1/incidents/9a000000-0000-4000-8000-000000000099/investigations",
            headers={
                **workflow_headers,
                "Idempotency-Key": "workflow-investigation-missing-incident",
                "X-Request-ID": "missing-request",
                "X-Correlation-ID": "missing-correlation",
            },
            json={},
        )

        assert missing_response.status_code == 404
        assert missing_response.json() == {
            "error": {"code": "INCIDENT_NOT_FOUND", "message": "Incident not found"},
            "request_id": "missing-request",
            "correlation_id": "missing-correlation",
        }
        assert "credential" not in missing_response.text.lower()

        assert len(tracked_providers) == 1
        provider_input = tracked_providers[0].last_sanitized_request
        assert provider_input is not None
        serialized_provider_evidence = json.dumps(
            provider_input.evidence, sort_keys=True
        )
        assert "null API response on initial render" in serialized_provider_evidence
        assert "Dashboard" in serialized_provider_evidence
        assert "revision-workflow-1" == provider_input.source_revision
    finally:
        ai_investigation_app.dependency_overrides.clear()
        get_settings.cache_clear()
