"""Core-to-Orchestrator-to-AI-to-Patch proposal workflow contract test."""

from __future__ import annotations

from collections.abc import AsyncGenerator

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from ai_investigation.main import app as ai_app
from ai_investigation.routers import _get_session as ai_get_session
from core_api.main import app as core_app
from patch_validation.clients.ai_investigation import AIInvestigationRecordClient
from patch_validation.main import app as patch_app
from patch_validation.patch_generation.routers import (
    get_investigation_record_client,
    get_session as patch_get_session,
)
from recovery_orchestrator.clients.ai_investigation import (
    AIInvestigationClient as RealAIInvestigationClient,
)
from recovery_orchestrator.clients.core_api import CoreAPIClient as RealCoreAPIClient
from recovery_orchestrator.clients.patch_validation import (
    PatchValidationClient as RealPatchValidationClient,
)
from recovery_orchestrator.main import app as orchestrator_app
from shared.config import get_settings

CORE_KEY = "patch-workflow-test-core-key"
AI_KEY = "patch-workflow-test-ai-key"
ORCHESTRATOR_KEY = "patch-workflow-test-orchestrator-key"
PATCH_KEY = "patch-workflow-test-patch-key"
CORE_URL = "http://core-api.patch-workflow.test"
AI_URL = "http://ai-investigation.patch-workflow.test"
PATCH_URL = "http://patch-validation.patch-workflow.test"


@pytest.mark.asyncio
async def test_patch_proposal_contract_runs_through_authenticated_orchestrator(
    api_client: httpx.AsyncClient,
    test_db_session: AsyncSession,
    monkeypatch,
):
    monkeypatch.setenv("CORE_API_KEY_RECOVERY_ORCHESTRATOR", f"{CORE_KEY}:operator")
    monkeypatch.setenv("AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR", AI_KEY)
    monkeypatch.setenv("AI_INVESTIGATION_KEY_PATCH_VALIDATION", AI_KEY)
    monkeypatch.setenv("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", ORCHESTRATOR_KEY)
    monkeypatch.setenv("PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR", PATCH_KEY)
    monkeypatch.setenv("AI_PROVIDER", "mock")
    get_settings.cache_clear()

    async def override_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
        yield test_db_session

    ai_app.dependency_overrides[ai_get_session] = override_session
    patch_app.dependency_overrides[patch_get_session] = override_session
    patch_app.dependency_overrides[get_investigation_record_client] = lambda: (
        AIInvestigationRecordClient(
            base_url=AI_URL,
            service_key=AI_KEY,
            transport=ASGITransport(app=ai_app),
        )
    )

    import recovery_orchestrator.investigation_dispatch as investigation_dispatch
    import recovery_orchestrator.patch_generation_dispatch as patch_dispatch

    monkeypatch.setattr(
        investigation_dispatch,
        "CoreAPIClient",
        lambda **kwargs: RealCoreAPIClient(
            base_url=CORE_URL,
            service_credential=f"{CORE_KEY}:operator",
            transport=ASGITransport(app=core_app),
        ),
    )
    monkeypatch.setattr(
        investigation_dispatch,
        "AIInvestigationClient",
        lambda **kwargs: RealAIInvestigationClient(
            base_url=AI_URL,
            service_key=AI_KEY,
            transport=ASGITransport(app=ai_app),
        ),
    )
    monkeypatch.setattr(
        patch_dispatch,
        "AIInvestigationClient",
        lambda **kwargs: RealAIInvestigationClient(
            base_url=AI_URL,
            service_key=AI_KEY,
            transport=ASGITransport(app=ai_app),
        ),
    )
    monkeypatch.setattr(
        patch_dispatch,
        "PatchValidationClient",
        lambda **kwargs: RealPatchValidationClient(
            base_url=PATCH_URL,
            service_key=PATCH_KEY,
            transport=ASGITransport(app=patch_app),
        ),
    )

    try:
        created = await api_client.post(
            "/api/v1/incidents",
            headers={
                "Authorization": f"Bearer {CORE_KEY}",
                "Idempotency-Key": "patch-flow-create-incident",
            },
            json={
                "application_name": "demo-app",
                "environment": "test",
                "error_type": "rendering_failure",
                "error_message": "Dashboard render failed",
                "source": "frontend",
                "evidence": {"trace": "empty collection"},
            },
        )
        assert created.status_code == 201
        incident_id = created.json()["incident_id"]

        async with httpx.AsyncClient(
            transport=ASGITransport(app=orchestrator_app),
            base_url="http://recovery-orchestrator.patch-workflow.test",
        ) as orchestrator_client:
            investigation_response = await orchestrator_client.post(
                f"/api/v1/incidents/{incident_id}/investigations",
                headers={
                    "Authorization": f"Bearer {ORCHESTRATOR_KEY}",
                    "Idempotency-Key": "patch-flow-investigation-key",
                    "X-Request-ID": "patch-flow-investigation-request",
                    "X-Correlation-ID": "patch-flow-correlation",
                },
                json={"source_revision": "patch-flow-source-rev"},
            )
            assert investigation_response.status_code == 200
            investigation = investigation_response.json()

            proposal_response = await orchestrator_client.post(
                f"/api/v1/incidents/{incident_id}/patches",
                headers={
                    "Authorization": f"Bearer {ORCHESTRATOR_KEY}",
                    "Idempotency-Key": "patch-flow-generation-key",
                    "X-Request-ID": "patch-flow-generation-request",
                    "X-Correlation-ID": "patch-flow-correlation",
                },
                json={
                    "investigation_id": investigation["investigation_id"],
                    "source_revision": "patch-flow-source-rev",
                    "source_context_reference": "snapshot:patch-flow-source-rev",
                    "source_context": [
                        {
                            "path": "src/app.py",
                            "content": "def render(items):\n    return items[0]\n",
                        }
                    ],
                },
            )
            assert proposal_response.status_code == 201, proposal_response.text
            proposal = proposal_response.json()
            assert proposal["incident_id"] == incident_id
            assert proposal["investigation_id"] == investigation["investigation_id"]
            assert proposal["patch_version"] == 1
            assert proposal["source_revision"] == "patch-flow-source-rev"
            assert proposal["generation_status"] == "COMPLETED"
            assert proposal["status"] == "AWAITING_APPROVAL"
            assert proposal["provider_name"] == "mock"
            assert proposal["request_id"] == "patch-flow-generation-request"
            assert proposal["correlation_id"] == "patch-flow-correlation"
            assert "diff --git a/src/app.py b/src/app.py" in proposal["patch_diff"]

            missing_response = await orchestrator_client.post(
                f"/api/v1/incidents/{incident_id}/patches",
                headers={
                    "Authorization": f"Bearer {ORCHESTRATOR_KEY}",
                    "Idempotency-Key": "patch-flow-missing-investigation-key",
                    "X-Request-ID": "patch-flow-missing-request",
                    "X-Correlation-ID": "patch-flow-correlation",
                },
                json={
                    "investigation_id": "9a000000-0000-4000-8000-000000000099",
                    "source_revision": "patch-flow-source-rev",
                    "source_context_reference": "snapshot:patch-flow-source-rev",
                    "source_context": [
                        {"path": "src/app.py", "content": "pass\n"}
                    ],
                },
            )
        assert missing_response.status_code == 404
        assert missing_response.json()["error"] == {
            "code": "INVESTIGATION_NOT_FOUND",
            "message": "Investigation not found",
        }
        assert "provider exception" not in missing_response.text.lower()
    finally:
        ai_app.dependency_overrides.clear()
        patch_app.dependency_overrides.clear()
        get_settings.cache_clear()
