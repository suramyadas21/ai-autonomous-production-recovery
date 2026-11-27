"""Contract test for the Orchestrator AI client and AI Investigation API."""

from __future__ import annotations

import os

import pytest
import pytest_asyncio
from fastapi import Request
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession

from ai_investigation.main import app as ai_investigation_app
from ai_investigation.routers import _get_session as ai_get_session
from recovery_orchestrator.clients.ai_investigation import (
    AIInvestigationClient,
    InvestigationRequestBody,
)
from shared.config import get_settings


@pytest.mark.asyncio
async def test_orchestrator_ai_client_contract_with_supplied_incident_evidence(
    db_session: AsyncSession,
    monkeypatch,
):
    monkeypatch.setenv("AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR", "contract-service-key")
    monkeypatch.setenv("AI_PROVIDER", "mock")
    get_settings.cache_clear()

    async def override_session(request: Request):
        yield db_session

    ai_investigation_app.dependency_overrides[ai_get_session] = override_session
    try:
        client = AIInvestigationClient(
            base_url="http://ai-investigation",
            service_key=os.environ["AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR"],
            transport=ASGITransport(app=ai_investigation_app),
        )
        result = await client.investigate(
            "9a000000-0000-4000-8000-000000000001",
            InvestigationRequestBody(
                application_name="demo-web-app",
                environment="local",
                error_type="rendering_failure",
                error_message="Dashboard failed to render",
                source="frontend",
                evidence=[
                    {
                        "evidence_type": "log",
                        "evidence_reference": "console log",
                        "evidence_metadata": {"api_key": "contract-only-secret"},
                    }
                ],
                source_revision="revision-contract",
            ),
            request_id="contract-request",
            correlation_id="contract-correlation",
            idempotency_key="contract-attempt-1",
        )

        assert result.incident_id == "9a000000-0000-4000-8000-000000000001"
        assert result.provider_name == "mock"
        assert result.request_id == "contract-request"
        assert result.correlation_id == "contract-correlation"
    finally:
        ai_investigation_app.dependency_overrides.clear()
        get_settings.cache_clear()
