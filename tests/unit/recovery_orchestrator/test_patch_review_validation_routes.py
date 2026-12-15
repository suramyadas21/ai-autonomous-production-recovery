"""Tests for authenticated patch retrieval and validation proxy routes."""

from __future__ import annotations

import httpx
import pytest
from httpx import ASGITransport

import recovery_orchestrator.patch_generation_router as patch_routes
from recovery_orchestrator.clients.patch_validation import (
    PatchGenerationResult,
    PatchValidationClient,
    PatchValidationResult,
)
from recovery_orchestrator.main import app
from shared.config import get_settings

INCIDENT_ID = "9a000000-0000-4000-8000-000000000001"
PATCH_ID = "9a000000-0000-4000-8000-000000000003"
CALLER_KEY = "review-route-caller-key"
PATCH_KEY = "review-route-patch-service-key"


def patch_payload(**context):
    status = context.pop("status", "AWAITING_APPROVAL")
    return PatchGenerationResult(
        patch_id=PATCH_ID,
        incident_id=INCIDENT_ID,
        investigation_id="9a000000-0000-4000-8000-000000000002",
        patch_version=1,
        source_revision="demo-baseline-v1",
        generation_status="COMPLETED",
        status=status,
        description="Repair null data handling",
        patch_diff="diff --git a/src/lib/dashboard-data.mjs b/src/lib/dashboard-data.mjs\n",
        risk_level="LOW",
        provider_name="mock",
        model_name="mock-v1",
        prompt_version="test",
        request_id=context["request_id"],
        correlation_id=context["correlation_id"],
    )


class FakePatchClient:
    async def get_patch(self, _incident_id, _patch_id, **context):
        return patch_payload(**context)

    async def validate_patch(self, _incident_id, patch_id, **context):
        return PatchValidationResult(
            outcome="BLOCKED",
            validation_id=None,
            validation_status=None,
            patch_id=patch_id,
            patch_version=1,
            source_revision="demo-baseline-v1",
            failure_category=None,
            test_results=None,
            evidence={},
            details="Isolated validation environment is unavailable",
            request_id=context["request_id"],
            correlation_id=context["correlation_id"],
        )

    async def decide_patch_approval(self, _incident_id, _patch_id, *, decision, operator_id, **context):
        return patch_payload(
            **context,
            status="APPROVED" if decision == "APPROVE" else "REJECTED",
        )


@pytest.fixture(autouse=True)
def service_settings(monkeypatch):
    monkeypatch.setenv("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", CALLER_KEY)
    monkeypatch.setenv("PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR", PATCH_KEY)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_patch_retrieval_and_validation_routes_require_workflow_auth(monkeypatch):
    fake = FakePatchClient()
    monkeypatch.setattr(patch_routes, "_patch_client", lambda: fake)
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://orchestrator"
    ) as client:
        unauthorized = await client.get(
            f"/api/v1/incidents/{INCIDENT_ID}/patches/{PATCH_ID}"
        )
        headers = {"Authorization": f"Bearer {CALLER_KEY}"}
        retrieved = await client.get(
            f"/api/v1/incidents/{INCIDENT_ID}/patches/{PATCH_ID}", headers=headers
        )
        validation = await client.post(
            f"/api/v1/incidents/{INCIDENT_ID}/patches/{PATCH_ID}/validations",
            headers=headers,
        )

    assert unauthorized.status_code == 401
    assert retrieved.status_code == 200
    assert "dashboard-data.mjs" in retrieved.json()["patch_diff"]
    assert validation.status_code == 200
    assert validation.json()["outcome"] == "BLOCKED"
    assert "unavailable" in validation.json()["details"]


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["PASSED", "FAILED", "ABANDONED", "BLOCKED"])
async def test_validation_route_preserves_returned_outcome(monkeypatch, outcome):
    class OutcomeClient(FakePatchClient):
        async def validate_patch(self, _incident_id, patch_id, **context):
            return PatchValidationResult(
                outcome=outcome,
                validation_id=None,
                validation_status=outcome if outcome in {"PASSED", "FAILED", "ABANDONED"} else None,
                patch_id=patch_id,
                patch_version=1,
                source_revision="demo-baseline-v1",
                failure_category=None,
                test_results={"unit": {"passed": outcome == "PASSED"}},
                evidence={},
                details=None,
                request_id=context["request_id"],
                correlation_id=context["correlation_id"],
            )

    monkeypatch.setattr(patch_routes, "_patch_client", lambda: OutcomeClient())
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://orchestrator"
    ) as client:
        response = await client.post(
            f"/api/v1/incidents/{INCIDENT_ID}/patches/{PATCH_ID}/validations",
            headers={"Authorization": f"Bearer {CALLER_KEY}"},
        )
    assert response.status_code == 200
    assert response.json()["outcome"] == outcome


@pytest.mark.asyncio
async def test_decision_route_requires_workflow_auth_and_forwards_explicit_decision(monkeypatch):
    fake = FakePatchClient()
    monkeypatch.setattr(patch_routes, "_patch_client", lambda: fake)
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://orchestrator"
    ) as client:
        path = f"/api/v1/incidents/{INCIDENT_ID}/patches/{PATCH_ID}/approval"
        unauthorized = await client.post(path, json={"decision": "APPROVE", "operator_id": "operator-1"})
        decided = await client.post(
            path,
            json={"decision": "REJECT", "operator_id": "operator-1"},
            headers={"Authorization": f"Bearer {CALLER_KEY}"},
        )
    assert unauthorized.status_code == 401
    assert decided.status_code == 200
    assert decided.json()["status"] == "REJECTED"


@pytest.mark.asyncio
async def test_patch_validation_client_keeps_service_key_server_side_and_posts_real_result():
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={
            "outcome": "FAILED",
            "validation_id": None,
            "validation_status": "FAILED",
            "patch_id": PATCH_ID,
            "patch_version": 1,
            "source_revision": "revision",
            "failure_category": "SUBSTANTIVE",
            "test_results": {"unit": {"passed": False}},
            "evidence": {},
            "details": "Unit tests failed",
            "request_id": "request-1",
            "correlation_id": "correlation-1",
        })

    client = PatchValidationClient(
        base_url="http://patch-validation",
        service_key=PATCH_KEY,
        transport=httpx.MockTransport(handler),
    )
    result = await client.validate_patch(
        INCIDENT_ID,
        PATCH_ID,
        request_id="request-1",
        correlation_id="correlation-1",
    )

    assert result.outcome == "FAILED"
    assert requests[0].method == "POST"
    assert requests[0].url.path.endswith(f"/{PATCH_ID}/validations")
    assert requests[0].headers["Authorization"] == f"Bearer {PATCH_KEY}"


@pytest.mark.asyncio
async def test_patch_decision_client_uses_server_side_service_auth_and_explicit_payload():
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        payload = patch_payload(request_id="request-1", correlation_id="correlation-1").model_dump(mode="json")
        payload["status"] = "APPROVED"
        return httpx.Response(200, json=payload)

    client = PatchValidationClient(
        base_url="http://patch-validation",
        service_key=PATCH_KEY,
        transport=httpx.MockTransport(handler),
    )
    result = await client.decide_patch_approval(
        INCIDENT_ID,
        PATCH_ID,
        decision="APPROVE",
        operator_id="operator-1",
        request_id="request-1",
        correlation_id="correlation-1",
    )

    assert result.status == "APPROVED"
    assert requests[0].headers["Authorization"] == f"Bearer {PATCH_KEY}"
    assert requests[0].url.path.endswith(f"/{PATCH_ID}/approval")
    assert requests[0].content == b'{"decision":"APPROVE","operator_id":"operator-1"}'
