"""Core API investigation authorization and dispatch contract tests."""

import httpx
import pytest

import core_api.routers.workflows as workflows
from core_api.clients.recovery_orchestrator import RecoveryOrchestratorUnavailable
from shared.config import get_settings

INCIDENT_ID = "00000000-0000-4000-8000-000000000001"
PATH = f"/api/v1/incidents/{INCIDENT_ID}/investigations"


@pytest.fixture(autouse=True)
def clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class FakeOrchestratorClient:
    def __init__(self, *, base_url: str, dispatch_key: str):
        self.base_url = base_url
        self.dispatch_key = dispatch_key

    async def start_investigation(self, incident_id: str, **kwargs):
        self.args = (incident_id, kwargs)
        return httpx.Response(
            200,
            json={
                "investigation_id": "investigation-1",
                "incident_id": incident_id,
                "source_revision": kwargs["source_revision"],
                "probable_root_cause": "A test dependency failed.",
                "confidence": 0.9,
                "findings": ["Dependency unavailable"],
                "recommended_actions": ["Restore dependency"],
                "relevant_files": [],
                "potential_risks": [],
                "missing_information": [],
                "requires_human_review": True,
                "provider_name": "mock",
                "model_name": "mock",
                "prompt_version": "test",
                "request_id": kwargs["request_id"],
                "correlation_id": kwargs["correlation_id"],
            },
        )


@pytest.mark.asyncio
async def test_investigation_route_requires_operator_authentication(api_client, monkeypatch):
    monkeypatch.setenv("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", "dispatch-key")
    get_settings.cache_clear()

    response = await api_client.post(PATH, headers={"Idempotency-Key": "attempt-1"}, json={})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.asyncio
async def test_investigation_route_requires_dispatch_configuration(api_client, monkeypatch):
    monkeypatch.delenv("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", raising=False)
    get_settings.cache_clear()

    response = await api_client.post(
        PATH,
        headers={"Authorization": "Bearer contract-test-operator-key", "Idempotency-Key": "attempt-2"},
        json={},
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "WORKFLOW_DISPATCH_UNAVAILABLE"


@pytest.mark.asyncio
async def test_investigation_route_returns_safe_downstream_failure(api_client, monkeypatch):
    class UnavailableClient:
        async def start_investigation(self, *_args, **_kwargs):
            raise RecoveryOrchestratorUnavailable

    monkeypatch.setenv("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", "dispatch-key")
    get_settings.cache_clear()
    monkeypatch.setattr(workflows, "RecoveryOrchestratorClient", lambda **_kwargs: UnavailableClient())

    response = await api_client.post(
        PATH,
        headers={
            "Authorization": "Bearer contract-test-operator-key",
            "Idempotency-Key": "attempt-3",
            "X-Request-ID": "request-3",
            "X-Correlation-ID": "correlation-3",
        },
        json={},
    )

    assert response.status_code == 503
    assert response.json() == {
        "error": {"code": "WORKFLOW_DISPATCH_UNAVAILABLE", "message": "Recovery Orchestrator is unavailable"},
        "request_id": "request-3",
        "correlation_id": "correlation-3",
    }
    assert "dispatch-key" not in response.text


@pytest.mark.asyncio
async def test_investigation_route_dispatches_and_returns_result(api_client, monkeypatch):
    monkeypatch.setenv("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", "dispatch-key")
    get_settings.cache_clear()
    fake = FakeOrchestratorClient(
        base_url="http://127.0.0.1:8001", dispatch_key="dispatch-key"
    )
    monkeypatch.setattr(workflows, "RecoveryOrchestratorClient", lambda **_kwargs: fake)

    response = await api_client.post(
        PATH,
        headers={
            "Authorization": "Bearer contract-test-operator-key",
            "Idempotency-Key": "attempt-4",
            "X-Request-ID": "request-4",
            "X-Correlation-ID": "correlation-4",
        },
        json={"source_revision": "revision-4"},
    )

    assert response.status_code == 200
    assert response.json()["findings"] == ["Dependency unavailable"]
    assert response.json()["request_id"] == "request-4"
    assert response.json()["correlation_id"] == "correlation-4"
    assert fake.args[0] == INCIDENT_ID
    assert fake.args[1] == {
        "source_revision": "revision-4",
        "request_id": "request-4",
        "correlation_id": "correlation-4",
        "idempotency_key": "attempt-4",
    }


@pytest.mark.asyncio
async def test_structured_orchestrator_500_becomes_safe_workflow_failure(api_client, monkeypatch):
    class FailedOrchestratorClient:
        async def start_investigation(self, _incident_id: str, **kwargs):
            return httpx.Response(
                500,
                json={
                    "error": {
                        "code": "INVESTIGATION_FAILED",
                        "message": "internal detail sentinel",
                    },
                    "request_id": kwargs["request_id"],
                    "correlation_id": kwargs["correlation_id"],
                },
            )

    monkeypatch.setenv("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", "dispatch-key")
    get_settings.cache_clear()
    monkeypatch.setattr(
        workflows,
        "RecoveryOrchestratorClient",
        lambda **_kwargs: FailedOrchestratorClient(),
    )

    response = await api_client.post(
        PATH,
        headers={
            "Authorization": "Bearer contract-test-operator-key",
            "Idempotency-Key": "attempt-500",
            "X-Request-ID": "request-500",
            "X-Correlation-ID": "correlation-500",
        },
        json={},
    )

    assert response.status_code == 502
    assert response.json() == {
        "error": {
            "code": "WORKFLOW_FAILED",
            "message": "Investigation workflow failed",
        },
        "request_id": "request-500",
        "correlation_id": "correlation-500",
    }
    assert "internal detail sentinel" not in response.text
