"""Runtime tests for Orchestrator patch-proposal dispatch."""

from __future__ import annotations

import httpx
import pytest
from httpx import ASGITransport

from recovery_orchestrator.clients.ai_investigation import (
    AIInvestigationClientError,
    InvestigationResult,
)
from recovery_orchestrator.clients.patch_validation import (
    PatchGenerationRequestBody,
    PatchGenerationResult,
    PatchValidationClientError,
)
from recovery_orchestrator.main import app
from shared.config import get_settings

INCIDENT_ID = "9a000000-0000-4000-8000-000000000001"
INVESTIGATION_ID = "9a000000-0000-4000-8000-000000000002"
CALLER_KEY = "test-workflow-caller-key"
PATCH_KEY = "test-patch-service-key"


def _investigation(**context) -> InvestigationResult:
    return InvestigationResult(
        investigation_id=INVESTIGATION_ID,
        incident_id=INCIDENT_ID,
        source_revision="source-rev-1",
        probable_root_cause="Renderer assumes at least one item",
        confidence=0.8,
        findings=["Empty collection causes an index error"],
        recommended_actions=["Handle empty collections"],
        relevant_files=["src/app.py"],
        potential_risks=["Changes may affect empty-state rendering"],
        missing_information=[],
        requires_human_review=True,
        provider_name="mock",
        model_name="deterministic-mock-v1",
        prompt_version="mock-investigation-v1",
        request_id=context["request_id"],
        correlation_id=context["correlation_id"],
    )


def _proposal(**context) -> PatchGenerationResult:
    return PatchGenerationResult(
        patch_id="9a000000-0000-4000-8000-000000000003",
        incident_id=INCIDENT_ID,
        investigation_id=INVESTIGATION_ID,
        patch_version=1,
        source_revision="source-rev-1",
        generation_status="COMPLETED",
        status="AWAITING_APPROVAL",
        description="Handle empty collections",
        patch_diff="diff --git a/src/app.py b/src/app.py\n...",
        risk_level="LOW",
        provider_name="mock",
        model_name="deterministic-mock-patch-v1",
        prompt_version="mock-patch-generation-v1",
        request_id=context["request_id"],
        correlation_id=context["correlation_id"],
    )


@pytest.fixture(autouse=True)
def workflow_settings(monkeypatch):
    monkeypatch.setenv("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", CALLER_KEY)
    monkeypatch.setenv("PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR", PATCH_KEY)
    monkeypatch.setenv("AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR", "test-ai-key")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_patch_workflow_reads_findings_and_dispatches_authenticated_proposal(
    monkeypatch,
):
    import recovery_orchestrator.patch_generation_dispatch as dispatch_module

    class FakeInvestigationClient:
        async def get_investigation(self, incident_id, investigation_id, **context):
            assert incident_id == INCIDENT_ID
            assert investigation_id == INVESTIGATION_ID
            self.context = context
            return _investigation(**context)

    class FakePatchClient:
        async def generate_patch(self, incident_id, body, **context):
            self.args = incident_id, body, context
            return _proposal(**context)

    investigation_client = FakeInvestigationClient()
    patch_client = FakePatchClient()
    monkeypatch.setattr(
        dispatch_module, "AIInvestigationClient", lambda **kwargs: investigation_client
    )
    monkeypatch.setattr(
        dispatch_module, "PatchValidationClient", lambda **kwargs: patch_client
    )
    body = {
        "investigation_id": INVESTIGATION_ID,
        "source_revision": "source-rev-1",
        "source_context_reference": "snapshot-1",
        "source_context": [
            {"path": "src/app.py", "content": "def render(items): return items[0]\n"}
        ],
    }
    headers = {
        "Authorization": f"Bearer {CALLER_KEY}",
        "Idempotency-Key": "patch-workflow-attempt-1",
        "X-Request-ID": "patch-workflow-request-1",
        "X-Correlation-ID": "patch-workflow-correlation-1",
    }
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://orchestrator"
    ) as client:
        response = await client.post(
            f"/api/v1/incidents/{INCIDENT_ID}/patches", headers=headers, json=body
        )

    assert response.status_code == 201
    assert response.json()["status"] == "AWAITING_APPROVAL"
    assert response.json()["patch_id"] == "9a000000-0000-4000-8000-000000000003"
    assert investigation_client.context == {
        "request_id": "patch-workflow-request-1",
        "correlation_id": "patch-workflow-correlation-1",
    }
    incident_id, forwarded, context = patch_client.args
    assert incident_id == INCIDENT_ID
    assert isinstance(forwarded, PatchGenerationRequestBody)
    assert forwarded.investigation_findings.relevant_files == ["src/app.py"]
    assert forwarded.investigation_findings.potential_risks == [
        "Changes may affect empty-state rendering"
    ]
    assert context == {
        "request_id": "patch-workflow-request-1",
        "correlation_id": "patch-workflow-correlation-1",
        "idempotency_key": "patch-workflow-attempt-1",
    }
    assert response.headers["x-request-id"] == "patch-workflow-request-1"
    assert response.headers["x-correlation-id"] == "patch-workflow-correlation-1"


@pytest.mark.asyncio
async def test_patch_workflow_returns_safe_missing_investigation_error(monkeypatch):
    import recovery_orchestrator.patch_generation_dispatch as dispatch_module

    class MissingInvestigationClient:
        async def get_investigation(self, *args, **kwargs):
            raise AIInvestigationClientError(404, "raw provider detail api_key=secret")

    monkeypatch.setattr(
        dispatch_module,
        "AIInvestigationClient",
        lambda **kwargs: MissingInvestigationClient(),
    )
    monkeypatch.setattr(
        dispatch_module,
        "PatchValidationClient",
        lambda **kwargs: pytest.fail("patch service must not be called"),
    )
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://orchestrator"
    ) as client:
        response = await client.post(
            f"/api/v1/incidents/{INCIDENT_ID}/patches",
            headers={
                "Authorization": f"Bearer {CALLER_KEY}",
                "Idempotency-Key": "missing-investigation-attempt",
                "X-Request-ID": "missing-patch-request",
                "X-Correlation-ID": "missing-patch-correlation",
            },
            json={
                "investigation_id": INVESTIGATION_ID,
                "source_revision": "source-rev-1",
                "source_context_reference": "snapshot-1",
                "source_context": [{"path": "src/app.py", "content": "pass\n"}],
            },
        )

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "INVESTIGATION_NOT_FOUND", "message": "Investigation not found"},
        "request_id": "missing-patch-request",
        "correlation_id": "missing-patch-correlation",
    }
    assert "secret" not in response.text
    assert "provider detail" not in response.text


@pytest.mark.asyncio
async def test_patch_workflow_forwards_missing_revision_for_safe_service_rejection(monkeypatch):
    import recovery_orchestrator.patch_generation_dispatch as dispatch_module

    class MissingRevisionInvestigationClient:
        async def get_investigation(self, *args, **context):
            return _investigation(**context).model_copy(
                update={"source_revision": None}
            )

    class SourceRevisionRejectingPatchClient:
        async def generate_patch(self, incident_id, body, **context):
            assert body.source_revision == "caller-asserted-revision"
            assert body.source_context_reference == "caller-asserted-snapshot"
            assert context["idempotency_key"] == "missing-source-revision"
            raise PatchValidationClientError(
                409,
                "PATCH_SOURCE_REVISION_UNAVAILABLE",
                "Persisted investigation has no source revision",
            )

    monkeypatch.setattr(
        dispatch_module,
        "AIInvestigationClient",
        lambda **kwargs: MissingRevisionInvestigationClient(),
    )
    monkeypatch.setattr(
        dispatch_module,
        "PatchValidationClient",
        lambda **kwargs: SourceRevisionRejectingPatchClient(),
    )
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://orchestrator"
    ) as client:
        response = await client.post(
            f"/api/v1/incidents/{INCIDENT_ID}/patches",
            headers={
                "Authorization": f"Bearer {CALLER_KEY}",
                "Idempotency-Key": "missing-source-revision",
                "X-Request-ID": "missing-revision-request",
                "X-Correlation-ID": "missing-revision-correlation",
            },
            json={
                "investigation_id": INVESTIGATION_ID,
                "source_revision": "caller-asserted-revision",
                "source_context_reference": "caller-asserted-snapshot",
                "source_context": [{"path": "src/app.py", "content": "pass\n"}],
            },
        )

    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "PATCH_SOURCE_REVISION_UNAVAILABLE",
        "message": "Persisted investigation has no source revision",
    }


@pytest.mark.asyncio
async def test_patch_workflow_forwards_revision_mismatch_for_safe_service_rejection(monkeypatch):
    import recovery_orchestrator.patch_generation_dispatch as dispatch_module

    class FoundInvestigationClient:
        async def get_investigation(self, *args, **context):
            return _investigation(**context)

    class SourceRevisionRejectingPatchClient:
        async def generate_patch(self, incident_id, body, **context):
            assert body.source_revision == "caller-asserted-revision"
            assert context["idempotency_key"] == "mismatched-source-revision"
            raise PatchValidationClientError(
                409,
                "PATCH_SOURCE_REVISION_CONFLICT",
                "Source revision does not match persisted investigation",
            )

    monkeypatch.setattr(
        dispatch_module,
        "AIInvestigationClient",
        lambda **kwargs: FoundInvestigationClient(),
    )
    monkeypatch.setattr(
        dispatch_module,
        "PatchValidationClient",
        lambda **kwargs: SourceRevisionRejectingPatchClient(),
    )
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://orchestrator"
    ) as client:
        response = await client.post(
            f"/api/v1/incidents/{INCIDENT_ID}/patches",
            headers={
                "Authorization": f"Bearer {CALLER_KEY}",
                "Idempotency-Key": "mismatched-source-revision",
                "X-Request-ID": "mismatched-revision-request",
                "X-Correlation-ID": "mismatched-revision-correlation",
            },
            json={
                "investigation_id": INVESTIGATION_ID,
                "source_revision": "caller-asserted-revision",
                "source_context_reference": "caller-asserted-snapshot",
                "source_context": [{"path": "src/app.py", "content": "pass\n"}],
            },
        )

    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "PATCH_SOURCE_REVISION_CONFLICT",
        "message": "Source revision does not match persisted investigation",
    }


@pytest.mark.asyncio
async def test_patch_workflow_returns_safe_provider_failure(monkeypatch):
    import recovery_orchestrator.patch_generation_dispatch as dispatch_module

    class FoundInvestigationClient:
        async def get_investigation(self, *args, **context):
            return _investigation(**context)

    class FailedPatchClient:
        async def generate_patch(self, *args, **kwargs):
            raise PatchValidationClientError(
                503, "PATCH_PROVIDER_UNAVAILABLE", "AI provider unavailable"
            )

    monkeypatch.setattr(
        dispatch_module, "AIInvestigationClient", lambda **kwargs: FoundInvestigationClient()
    )
    monkeypatch.setattr(
        dispatch_module, "PatchValidationClient", lambda **kwargs: FailedPatchClient()
    )
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://orchestrator"
    ) as client:
        response = await client.post(
            f"/api/v1/incidents/{INCIDENT_ID}/patches",
            headers={
                "Authorization": f"Bearer {CALLER_KEY}",
                "Idempotency-Key": "provider-failure-attempt",
                "X-Request-ID": "provider-failure-request",
                "X-Correlation-ID": "provider-failure-correlation",
            },
            json={
                "investigation_id": INVESTIGATION_ID,
                "source_revision": "source-rev-1",
                "source_context_reference": "snapshot-1",
                "source_context": [{"path": "src/app.py", "content": "pass\n"}],
            },
        )

    assert response.status_code == 503
    assert response.json()["error"] == {
        "code": "PATCH_PROVIDER_UNAVAILABLE",
        "message": "AI provider unavailable",
    }
    assert "provider exception" not in response.text
