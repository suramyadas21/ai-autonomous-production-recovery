"""Dashboard patch API contracts through the Core API boundary."""

from __future__ import annotations

import hashlib
from pathlib import Path

import httpx
import pytest
from httpx import AsyncClient

import core_api.routers.workflows as workflows
from shared.config import get_settings
from tests.contract.conftest import OPERATOR_HEADERS

INCIDENT_BODY = {
    "application_name": "dashboard-react-app",
    "environment": "staging",
    "error_type": "rendering_failure",
    "error_message": "React Dashboard component renders blank page when API data is null",
    "source": "frontend",
    "evidence": {
        "component": "Dashboard",
        "trigger": "null API response on initial render",
        "affected_version": "1.0.0",
    },
}
INVESTIGATION_ID = "9a000000-0000-4000-8000-000000000002"
PATCH_ID = "9a000000-0000-4000-8000-000000000003"
DISPATCH_KEY = "core-patch-contract-dispatch-key"


def patch_result(incident_id: str, *, request_id: str, correlation_id: str) -> dict:
    return {
        "patch_id": PATCH_ID,
        "incident_id": incident_id,
        "investigation_id": INVESTIGATION_ID,
        "patch_version": 1,
        "source_revision": "demo-baseline-v1",
        "generation_status": "COMPLETED",
        "status": "AWAITING_APPROVAL",
        "description": "Handle null dashboard data",
        "patch_diff": "diff --git a/src/lib/dashboard-data.mjs b/src/lib/dashboard-data.mjs\n",
        "risk_level": "LOW",
        "provider_name": "mock",
        "model_name": "mock-patch",
        "prompt_version": "test",
        "request_id": request_id,
        "correlation_id": correlation_id,
    }


class FakeOrchestratorClient:
    def __init__(self, **_kwargs):
        self.generation_call = None
        self.decision_call = None

    async def request_patch_generation(self, incident_id, body, **context):
        self.generation_call = (incident_id, body, context)
        return httpx.Response(
            201,
            json=patch_result(
                incident_id,
                request_id=context["request_id"],
                correlation_id=context["correlation_id"],
            ),
        )

    async def get_patch(self, incident_id, patch_id, **context):
        return httpx.Response(
            200,
            json=patch_result(
                incident_id,
                request_id=context["request_id"],
                correlation_id=context["correlation_id"],
            ),
        )

    async def validate_patch(self, incident_id, patch_id, **context):
        return httpx.Response(
            200,
            json={
                "outcome": "BLOCKED",
                "validation_id": None,
                "validation_status": None,
                "patch_id": patch_id,
                "patch_version": 1,
                "source_revision": "demo-baseline-v1",
                "failure_category": None,
                "test_results": None,
                "evidence": {},
                "details": "Trusted source revision is unavailable",
                "request_id": context["request_id"],
                "correlation_id": context["correlation_id"],
            },
        )

    async def decide_patch_approval(self, incident_id, patch_id, **context):
        self.decision_call = (incident_id, patch_id, context)
        return httpx.Response(
            200,
            json={
                **patch_result(
                    incident_id,
                    request_id=context["request_id"],
                    correlation_id=context["correlation_id"],
                ),
                "patch_id": patch_id,
                "status": "APPROVED" if context["decision"] == "APPROVE" else "REJECTED",
            },
        )


@pytest.fixture(autouse=True)
def workflow_settings(monkeypatch):
    monkeypatch.setenv("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", DISPATCH_KEY)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def create_sample_incident(api_client: AsyncClient) -> str:
    response = await api_client.post(
        "/api/v1/incidents", json=INCIDENT_BODY, headers=OPERATOR_HEADERS
    )
    assert response.status_code == 201
    return response.json()["incident_id"]


@pytest.mark.asyncio
async def test_patch_generation_uses_associated_investigation_and_trusted_source(
    api_client: AsyncClient, monkeypatch
):
    fake = FakeOrchestratorClient()
    monkeypatch.setattr(workflows, "RecoveryOrchestratorClient", lambda **kwargs: fake)
    incident_id = await create_sample_incident(api_client)
    source = Path("demo/sample-react-app/src/lib/dashboard-data.mjs").resolve()
    before_hash = hashlib.sha256(source.read_bytes()).hexdigest()

    response = await api_client.post(
        f"/api/v1/incidents/{incident_id}/patches",
        json={"investigation_id": INVESTIGATION_ID},
        headers={
            **OPERATOR_HEADERS,
            "Idempotency-Key": "dashboard-patch-generation-1",
            "X-Request-ID": "patch-request-1",
            "X-Correlation-ID": "patch-correlation-1",
        },
    )

    assert response.status_code == 201, response.text
    assert response.json()["incident_id"] == incident_id
    assert response.json()["investigation_id"] == INVESTIGATION_ID
    actual_incident, body, call_context = fake.generation_call
    assert actual_incident == incident_id
    assert body["source_revision"] == "demo-baseline-v1"
    assert body["source_context_reference"] == "demo-snapshot-v1"
    assert body["source_context"] == [{
        "path": "src/lib/dashboard-data.mjs",
        "content": source.read_text(encoding="utf-8"),
    }]
    assert call_context["idempotency_key"] == "dashboard-patch-generation-1"
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before_hash


@pytest.mark.asyncio
async def test_patch_routes_require_authentication(api_client: AsyncClient):
    incident_id = "9a000000-0000-4000-8000-000000000001"
    generation = await api_client.post(
        f"/api/v1/incidents/{incident_id}/patches",
        json={"investigation_id": INVESTIGATION_ID},
    )
    retrieval = await api_client.get(
        f"/api/v1/incidents/{incident_id}/patches/{PATCH_ID}"
    )
    validation = await api_client.post(
        f"/api/v1/incidents/{incident_id}/patches/{PATCH_ID}/validations"
    )
    decision = await api_client.post(
        f"/api/v1/incidents/{incident_id}/patches/{PATCH_ID}/approval",
        json={"decision": "APPROVE"},
    )
    assert [generation.status_code, retrieval.status_code, validation.status_code, decision.status_code] == [401, 401, 401, 401]


@pytest.mark.asyncio
async def test_patch_decision_requires_explicit_authenticated_operator_action(api_client, monkeypatch):
    fake = FakeOrchestratorClient()
    monkeypatch.setattr(workflows, "RecoveryOrchestratorClient", lambda **kwargs: fake)
    incident_id = await create_sample_incident(api_client)
    path = f"/api/v1/incidents/{incident_id}/patches/{PATCH_ID}/approval"

    missing_decision = await api_client.post(path, json={}, headers=OPERATOR_HEADERS)
    monkeypatch.setenv("CORE_API_KEY_AUDIT", "test-auditor-key:auditor")
    unauthorized_role = await api_client.post(
        path,
        json={"decision": "APPROVE"},
        headers={"Authorization": "Bearer test-auditor-key"},
    )
    approved = await api_client.post(
        path,
        json={"decision": "APPROVE"},
        headers={**OPERATOR_HEADERS, "X-Request-ID": "approval-request", "X-Correlation-ID": "approval-correlation"},
    )

    assert missing_decision.status_code == 422
    assert unauthorized_role.status_code == 403
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"
    assert fake.decision_call is not None
    assert fake.decision_call[2]["decision"] == "APPROVE"
    assert fake.decision_call[2]["operator_id"] == "test-operator"


@pytest.mark.asyncio
async def test_patch_generation_rejects_non_sample_and_arbitrary_paths(
    api_client: AsyncClient, monkeypatch
):
    fake = FakeOrchestratorClient()
    monkeypatch.setattr(workflows, "RecoveryOrchestratorClient", lambda **kwargs: fake)
    non_sample = {**INCIDENT_BODY, "application_name": "other-dashboard"}
    created = await api_client.post(
        "/api/v1/incidents", json=non_sample, headers=OPERATOR_HEADERS
    )
    incident_id = created.json()["incident_id"]

    rejected = await api_client.post(
        f"/api/v1/incidents/{incident_id}/patches",
        json={"investigation_id": INVESTIGATION_ID},
        headers={**OPERATOR_HEADERS, "Idempotency-Key": "not-sample"},
    )
    arbitrary_path = await api_client.post(
        f"/api/v1/incidents/{incident_id}/patches",
        json={"investigation_id": INVESTIGATION_ID, "path": "../../outside"},
        headers={**OPERATOR_HEADERS, "Idempotency-Key": "arbitrary-path"},
    )

    assert rejected.status_code == 404
    assert arbitrary_path.status_code == 422
    assert fake.generation_call is None


@pytest.mark.asyncio
async def test_patch_retrieval_and_validation_return_actual_service_outcomes(
    api_client: AsyncClient, monkeypatch
):
    fake = FakeOrchestratorClient()
    monkeypatch.setattr(workflows, "RecoveryOrchestratorClient", lambda **kwargs: fake)

    patch_response = await api_client.get(
        f"/api/v1/incidents/9a000000-0000-4000-8000-000000000001/patches/{PATCH_ID}",
        headers=OPERATOR_HEADERS,
    )
    validation_response = await api_client.post(
        f"/api/v1/incidents/9a000000-0000-4000-8000-000000000001/patches/{PATCH_ID}/validations",
        headers=OPERATOR_HEADERS,
    )

    assert patch_response.status_code == 200
    assert "dashboard-data.mjs" in patch_response.json()["patch_diff"]
    assert validation_response.status_code == 200
    assert validation_response.json()["outcome"] == "BLOCKED"
    assert "Trusted source revision" in validation_response.json()["details"]
