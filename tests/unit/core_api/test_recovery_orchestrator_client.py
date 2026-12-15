"""Unit tests for the Core API's narrow Orchestrator HTTP client."""

import json

import httpx
import pytest
from fastapi.security import HTTPAuthorizationCredentials

from core_api.clients.recovery_orchestrator import (
    RecoveryOrchestratorClient,
    RecoveryOrchestratorUnavailable,
)
from recovery_orchestrator.clients.core_api import CoreAPIClient
from recovery_orchestrator.auth import require_workflow_caller
from shared.config import get_settings


@pytest.mark.asyncio
async def test_client_forwards_contract_headers_and_source_revision():
    seen = {}

    async def handle(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = request.headers
        seen["body"] = request.content
        return httpx.Response(200, json={"ok": True})

    client = RecoveryOrchestratorClient(
        base_url="http://orchestrator.test/",
        dispatch_key="server-side-dispatch-key",
        transport=httpx.MockTransport(handle),
    )
    response = await client.start_investigation(
        "00000000-0000-4000-8000-000000000001",
        source_revision="revision-1",
        request_id="request-1",
        correlation_id="correlation-1",
        idempotency_key="investigation-1",
    )

    assert response.status_code == 200
    assert seen["url"].endswith(
        "/api/v1/incidents/00000000-0000-4000-8000-000000000001/investigations"
    )
    assert seen["headers"]["authorization"] == "Bearer server-side-dispatch-key"
    assert seen["headers"]["x-request-id"] == "request-1"
    assert seen["headers"]["x-correlation-id"] == "correlation-1"
    assert seen["headers"]["idempotency-key"] == "investigation-1"
    assert b'"source_revision":"revision-1"' in seen["body"]


@pytest.mark.asyncio
async def test_core_dispatch_bearer_matches_orchestrator_shared_setting(monkeypatch):
    expected_key = "matching-core-orchestrator-dispatch-test-key"
    monkeypatch.setenv("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", expected_key)
    get_settings.cache_clear()
    seen = {}

    async def handle(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers.get("authorization")
        return httpx.Response(200, json={"ok": True})

    try:
        client = RecoveryOrchestratorClient(
            base_url="http://orchestrator.test",
            dispatch_key=get_settings().recovery_orchestrator_dispatch_key,
            transport=httpx.MockTransport(handle),
        )
        await client.start_investigation(
            "00000000-0000-4000-8000-000000000001",
            source_revision=None,
            request_id="request-1",
            correlation_id="correlation-1",
            idempotency_key="investigation-1",
        )

        scheme, received_key = seen["authorization"].split(" ", 1)
        assert scheme == "Bearer"
        assert received_key == expected_key
        await require_workflow_caller(
            HTTPAuthorizationCredentials(scheme=scheme, credentials=received_key)
        )
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_orchestrator_core_api_bearer_maps_to_configured_operator_role(monkeypatch):
    from core_api.auth import UserRole, get_authenticated_user

    raw_key = "matching-orchestrator-to-core-api-test-key"
    monkeypatch.setenv("CORE_API_KEY_RECOVERY_ORCHESTRATOR", f"{raw_key}:operator")
    monkeypatch.delenv("CORE_API_TEST_OPERATOR_KEY", raising=False)
    seen = {}

    async def handle(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers.get("authorization")
        return httpx.Response(
            200,
            json={
                "incident_id": "00000000-0000-4000-8000-000000000001",
                "application_name": "demo",
                "environment": "staging",
                "error_type": "rendering_failure",
                "error_message": "render failed",
                "source": "frontend",
                "evidence": [],
            },
        )

    client = CoreAPIClient(
        base_url="http://core-api.test",
        service_credential=f"{raw_key}:operator",
        transport=httpx.MockTransport(handle),
    )
    await client.get_incident(
        "00000000-0000-4000-8000-000000000001",
        request_id="request-1",
        correlation_id="correlation-1",
    )

    scheme, received_key = seen["authorization"].split(" ", 1)
    assert scheme == "Bearer"
    user = await get_authenticated_user(
        HTTPAuthorizationCredentials(scheme=scheme, credentials=received_key)
    )
    assert received_key == raw_key
    assert user.role is UserRole.OPERATOR


@pytest.mark.asyncio
async def test_client_converts_transport_failure_to_safe_error():
    async def fail(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("internal connection detail")

    client = RecoveryOrchestratorClient(
        base_url="http://orchestrator.test",
        dispatch_key="server-side-dispatch-key",
        transport=httpx.MockTransport(fail),
    )

    with pytest.raises(RecoveryOrchestratorUnavailable):
        await client.start_investigation(
            "00000000-0000-4000-8000-000000000001",
            source_revision=None,
            request_id="request-1",
            correlation_id="correlation-1",
            idempotency_key="investigation-1",
        )


@pytest.mark.asyncio
async def test_client_forwards_patch_generation_retrieval_and_validation_server_side():
    seen: list[httpx.Request] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    client = RecoveryOrchestratorClient(
        base_url="http://orchestrator.test",
        dispatch_key="server-side-patch-dispatch-key",
        transport=httpx.MockTransport(handle),
    )
    incident_id = "00000000-0000-4000-8000-000000000001"
    patch_id = "00000000-0000-4000-8000-000000000002"
    body = {"investigation_id": "00000000-0000-4000-8000-000000000003"}
    await client.request_patch_generation(
        incident_id,
        body,
        request_id="request-patch",
        correlation_id="correlation-patch",
        idempotency_key="patch-idem",
    )
    await client.get_patch(
        incident_id,
        patch_id,
        request_id="request-get",
        correlation_id="correlation-get",
    )
    await client.validate_patch(
        incident_id,
        patch_id,
        request_id="request-validate",
        correlation_id="correlation-validate",
    )
    await client.decide_patch_approval(
        incident_id,
        patch_id,
        decision="APPROVE",
        operator_id="operator-1",
        request_id="request-approval",
        correlation_id="correlation-approval",
    )

    assert [request.method for request in seen] == ["POST", "GET", "POST", "POST"]
    assert [request.url.path.rsplit("/", 1)[-1] for request in seen] == [
        "patches", patch_id, "validations", "approval"
    ]
    assert all(
        request.headers["authorization"] == "Bearer server-side-patch-dispatch-key"
        for request in seen
    )
    assert b'"investigation_id"' in seen[0].content
    assert json.loads(seen[3].content) == {
        "decision": "APPROVE",
        "operator_id": "operator-1",
    }
