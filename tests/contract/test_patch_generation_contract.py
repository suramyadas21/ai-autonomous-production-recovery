"""Service-contract test for investigation findings to patch proposal."""

from __future__ import annotations

from collections.abc import AsyncGenerator

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from ai_investigation.main import app as ai_app
from ai_investigation.routers import _get_session as ai_get_session
from patch_validation.clients.ai_investigation import AIInvestigationRecordClient
from patch_validation.main import app as patch_app
from patch_validation.patch_generation.routers import (
    get_investigation_record_client,
    get_session as patch_get_session,
)
from shared.config import get_settings

CORE_OPERATOR_KEY = "contract-test-operator-key"
AI_SERVICE_KEY = "contract-patch-ai-key"
PATCH_SERVICE_KEY = "contract-patch-service-key"


@pytest.mark.asyncio
async def test_patch_generation_contract_from_incident_and_investigation_apis(
    api_client: httpx.AsyncClient,
    test_db_session: AsyncSession,
    monkeypatch,
):
    monkeypatch.setenv("AI_PROVIDER", "mock")
    monkeypatch.setenv("AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR", AI_SERVICE_KEY)
    monkeypatch.setenv("AI_INVESTIGATION_KEY_PATCH_VALIDATION", AI_SERVICE_KEY)
    monkeypatch.setenv("PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR", PATCH_SERVICE_KEY)
    get_settings.cache_clear()

    async def override_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
        yield test_db_session

    ai_app.dependency_overrides[ai_get_session] = override_session
    patch_app.dependency_overrides[patch_get_session] = override_session
    patch_app.dependency_overrides[get_investigation_record_client] = lambda: (
        AIInvestigationRecordClient(
            base_url="http://ai-investigation",
            service_key=AI_SERVICE_KEY,
            transport=ASGITransport(app=ai_app),
        )
    )
    try:
        incident_response = await api_client.post(
            "/api/v1/incidents",
            headers={
                "Authorization": f"Bearer {CORE_OPERATOR_KEY}",
                "Idempotency-Key": "patch-contract-incident-1",
            },
            json={
                "application_name": "demo-app",
                "environment": "test",
                "error_type": "rendering_failure",
                "error_message": "Dashboard failed",
                "source": "frontend",
                "evidence": {"trace": "Dashboard render failed"},
            },
        )
        assert incident_response.status_code == 201
        incident_id = incident_response.json()["incident_id"]

        async with httpx.AsyncClient(
            transport=ASGITransport(app=ai_app), base_url="http://ai-investigation"
        ) as ai_client:
            investigation_response = await ai_client.post(
                f"/api/v1/incidents/{incident_id}/investigations",
                headers={
                    "Authorization": f"Bearer {AI_SERVICE_KEY}",
                    "Idempotency-Key": "patch-contract-investigation-1",
                },
                json={
                    "application_name": "demo-app",
                    "environment": "test",
                    "error_type": "rendering_failure",
                    "error_message": "Dashboard failed",
                    "source": "frontend",
                    "evidence": [
                        {
                            "evidence_type": "log",
                            "evidence_reference": "trace",
                            "evidence_metadata": {"trace": "Dashboard render failed"},
                        }
                    ],
                    "source_revision": "contract-source-revision",
                },
            )
        assert investigation_response.status_code == 200
        findings = investigation_response.json()

        async with httpx.AsyncClient(
            transport=ASGITransport(app=patch_app), base_url="http://patch-validation"
        ) as patch_client:
            patch_response = await patch_client.post(
                f"/api/v1/incidents/{incident_id}/patches",
                headers={
                    "Authorization": f"Bearer {PATCH_SERVICE_KEY}",
                    "Idempotency-Key": "patch-contract-generation-1",
                    "X-Request-ID": "patch-contract-request",
                    "X-Correlation-ID": "patch-contract-correlation",
                },
                json={
                    "investigation_id": findings["investigation_id"],
                    "source_revision": "contract-source-revision",
                    "source_context_reference": "snapshot:contract-source-revision",
                    "investigation_findings": {
                        field: findings[field]
                        for field in (
                            "probable_root_cause",
                            "findings",
                            "recommended_actions",
                            "relevant_files",
                            "confidence",
                            "potential_risks",
                            "missing_information",
                        )
                    },
                    "source_context": [
                        {
                            "path": "src/app.py",
                            "content": "def render(items):\n    return items[0]\n",
                        }
                    ],
                },
            )
            assert patch_response.status_code == 201, patch_response.text
            proposal = patch_response.json()
            assert proposal["incident_id"] == incident_id
            assert proposal["investigation_id"] == findings["investigation_id"]
            assert proposal["source_revision"] == "contract-source-revision"
            assert proposal["generation_status"] == "COMPLETED"
            assert proposal["status"] == "AWAITING_APPROVAL"
            assert proposal["provider_name"] == "mock"
            assert proposal["model_name"] == "deterministic-mock-patch-v1"
            assert proposal["prompt_version"] == "mock-patch-generation-v1"
            assert proposal["request_id"] == "patch-contract-request"
            assert proposal["correlation_id"] == "patch-contract-correlation"
            assert "diff --git a/src/app.py b/src/app.py" in proposal["patch_diff"]

            persisted = await patch_client.get(
                f"/api/v1/incidents/{incident_id}/patches/{proposal['patch_id']}",
                headers={"Authorization": f"Bearer {PATCH_SERVICE_KEY}"},
            )
            assert persisted.status_code == 200
            assert persisted.json()["patch_id"] == proposal["patch_id"]
    finally:
        ai_app.dependency_overrides.clear()
        patch_app.dependency_overrides.clear()
        get_settings.cache_clear()
