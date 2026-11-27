"""Task 6 validation API outcome, persistence, and safety coverage."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from uuid import UUID

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from patch_validation.clients.ai_investigation import AIInvestigationRecord
from core_api.db.models import Incident
from ai_investigation.db.models import Investigation
from patch_validation.db.models import PatchProposal, ValidationRun
from patch_validation.main import app
from patch_validation.patch_generation.routers import (
    get_investigation_record_client,
    get_session,
)
from patch_validation.validation.routers import get_validation_runner
from patch_validation.validation.runner import (
    CheckResult,
    ValidationCheckResults,
    ValidationInfrastructureError,
)
from shared.models.patch import PatchStatus
from shared.models.validation import ValidationFailureCategory, ValidationStatus

INCIDENT_ID = UUID("9a000000-0000-4000-8000-000000000001")
INVESTIGATION_ID = UUID("9a000000-0000-4000-8000-000000000002")


class MatchingInvestigationClient:
    async def get_investigation(self, *args, **kwargs):
        return AIInvestigationRecord(
            investigation_id=str(INVESTIGATION_ID),
            incident_id=str(INCIDENT_ID),
            source_revision="revision-1",
            probable_root_cause="Missing empty-state handling",
            confidence=0.7,
            findings=["The renderer assumes at least one item"],
            recommended_actions=["Handle the empty collection"],
            relevant_files=["src/app.py"],
            potential_risks=[],
            missing_information=[],
            requires_human_review=True,
            provider_name="mock",
            model_name="mock-v1",
            prompt_version="mock-investigation-v1",
        )


@pytest_asyncio.fixture
async def patch_client(db_session: AsyncSession, monkeypatch):
    from shared.config import get_settings

    monkeypatch.setenv("PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR", "patch-generation-test-service-key")
    monkeypatch.setenv("AI_INVESTIGATION_KEY_PATCH_VALIDATION", "patch-investigation-test-service-key")
    monkeypatch.setenv("AI_PROVIDER", "mock")
    get_settings.cache_clear()
    db_session.add_all(
        [
            Incident(
                id=INCIDENT_ID,
                application_name="demo-app",
                environment="test",
                error_type="rendering_failure",
                error_message="Rendering failed",
                source="frontend",
            ),
            Investigation(
                id=INVESTIGATION_ID,
                incident_id=INCIDENT_ID,
                provider_name="mock",
                model_name="mock-v1",
                probable_root_cause="Missing empty-state handling",
                confidence=0.7,
                findings=["The renderer assumes at least one item"],
                recommendations=["Handle the empty collection"],
                source_revision="revision-1",
                prompt_version="mock-investigation-v1",
            ),
        ]
    )
    await db_session.commit()

    async def override_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_investigation_record_client] = lambda: MatchingInvestigationClient()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://patch-validation"
        ) as client:
            yield client, db_session
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


class PassingRunner:
    is_available = True

    async def run(self, **kwargs):
        return ValidationCheckResults(
            unit=CheckResult(True, {"checks": 3}),
            integration=CheckResult(True, {"checks": 2}),
            contract=CheckResult(True, {"checks": 4}),
            security=CheckResult(True, {"findings": 0}),
        )


class FailingRunner:
    is_available = True

    async def run(self, **kwargs):
        return ValidationCheckResults(
            unit=CheckResult(False, {"failed": 1}),
            integration=CheckResult(True, {}),
            contract=CheckResult(True, {}),
            security=CheckResult(True, {"findings": 0}),
        )


class TransientRunner:
    is_available = True

    async def run(self, **kwargs):
        raise ValidationInfrastructureError("private infrastructure detail")


class MissingRevisionClient:
    async def get_investigation(self, *args, **kwargs):
        return AIInvestigationRecord(
            investigation_id="9a000000-0000-4000-8000-000000000002",
            incident_id=str(INCIDENT_ID),
            source_revision=None,
            probable_root_cause="root",
            confidence=0.5,
            findings=[],
            recommended_actions=[],
            relevant_files=["src/app.py"],
            potential_risks=[],
            missing_information=[],
            requires_human_review=True,
            provider_name="mock",
            model_name="mock-v1",
            prompt_version=None,
        )


class MismatchedRevisionClient(MissingRevisionClient):
    async def get_investigation(self, *args, **kwargs):
        record = await super().get_investigation(*args, **kwargs)
        record.source_revision = "different-revision"
        return record


async def _generate_patch(client):
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers={
            "Authorization": "Bearer patch-generation-test-service-key",
            "Idempotency-Key": "task6-validation-patch-key",
            "X-Request-ID": "task6-request",
            "X-Correlation-ID": "task6-correlation",
        },
        json={
            "investigation_id": "9a000000-0000-4000-8000-000000000002",
            "source_revision": "revision-1",
            "source_context_reference": "source-snapshot-1",
            "investigation_findings": {
                "probable_root_cause": "Missing empty-state handling",
                "findings": ["The renderer assumes at least one item"],
                "recommended_actions": ["Handle the empty collection"],
                "relevant_files": ["src/app.py"],
                "confidence": 0.7,
                "potential_risks": [],
                "missing_information": [],
            },
            "source_context": [
                {"path": "src/app.py", "content": "def render(items):\n    return items[0]\n"}
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_validation_pass_persists_exact_proposal_fingerprint_and_status(
    patch_client,
):
    client, session = patch_client
    proposal = await _generate_patch(client)
    app.dependency_overrides[get_validation_runner] = lambda: PassingRunner()
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "PASSED"
    assert body["validation_status"] == "PASSED"
    assert body["validation_id"]
    assert body["patch_version"] == proposal["patch_version"]
    assert set(body["test_results"]) == {"unit", "integration", "contract", "security"}
    run = (await session.execute(select(ValidationRun))).scalar_one()
    patch = (await session.execute(select(PatchProposal))).scalar_one()
    assert run.id.hex == body["validation_id"].replace("-", "")
    assert run.patch_version == patch.version
    assert len(run.patch_fingerprint) == 64
    assert run.validation_status == ValidationStatus.PASSED
    assert run.failure_category is None
    assert patch.status == PatchStatus.VALIDATED


@pytest.mark.asyncio
async def test_substantive_check_failure_is_persisted_and_patch_is_ineligible(
    patch_client,
):
    client, session = patch_client
    proposal = await _generate_patch(client)
    app.dependency_overrides[get_validation_runner] = lambda: FailingRunner()
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "FAILED"
    assert body["validation_status"] == "FAILED"
    run = (await session.execute(select(ValidationRun))).scalar_one()
    patch = (await session.execute(select(PatchProposal))).scalar_one()
    assert run.failure_category == ValidationFailureCategory.SUBSTANTIVE
    assert patch.status == PatchStatus.FAILED


@pytest.mark.asyncio
async def test_missing_revision_is_api_blocked_without_validation_run(patch_client):
    client, session = patch_client
    proposal = await _generate_patch(client)
    app.dependency_overrides[get_investigation_record_client] = (
        lambda: MissingRevisionClient()
    )
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "BLOCKED"
    assert body["validation_id"] is None
    assert body["validation_status"] is None
    assert await session.scalar(select(ValidationRun.id)) is None
    patch = (await session.execute(select(PatchProposal))).scalar_one()
    assert patch.status == PatchStatus.PROPOSED


@pytest.mark.asyncio
async def test_mismatched_revision_is_blocked_without_validation_run(patch_client):
    client, session = patch_client
    proposal = await _generate_patch(client)
    app.dependency_overrides[get_investigation_record_client] = (
        lambda: MismatchedRevisionClient()
    )
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "BLOCKED"
    assert body["validation_id"] is None
    assert await session.scalar(select(ValidationRun.id)) is None


@pytest.mark.asyncio
async def test_unavailable_isolation_is_blocked_without_validation_run(patch_client):
    client, session = patch_client
    proposal = await _generate_patch(client)
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "BLOCKED"
    assert body["validation_id"] is None
    assert body["validation_status"] is None
    assert await session.scalar(select(ValidationRun.id)) is None


@pytest.mark.asyncio
async def test_started_infrastructure_failure_is_abandoned_with_safe_details(
    patch_client,
):
    client, session = patch_client
    proposal = await _generate_patch(client)
    app.dependency_overrides[get_validation_runner] = lambda: TransientRunner()
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "ABANDONED"
    assert body["validation_status"] == "ABANDONED"
    assert body["failure_category"] == "INFRASTRUCTURE_TRANSIENT"
    assert "private infrastructure detail" not in response.text
    run = (await session.execute(select(ValidationRun))).scalar_one()
    assert run.validation_status == ValidationStatus.ABANDONED
    assert run.failure_category == ValidationFailureCategory.INFRASTRUCTURE_TRANSIENT
    assert run.failure_details == "Isolated validation environment could not complete"


@pytest.mark.asyncio
async def test_modified_proposal_invalidates_old_pass_and_fails_integrity(
    patch_client,
):
    client, session = patch_client
    proposal = await _generate_patch(client)
    app.dependency_overrides[get_validation_runner] = lambda: PassingRunner()
    headers = {"Authorization": "Bearer patch-generation-test-service-key"}
    endpoint = f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations"
    first_response = await client.post(endpoint, headers=headers)
    assert first_response.json()["outcome"] == "PASSED"
    old_fingerprint = (await session.execute(select(ValidationRun))).scalar_one().patch_fingerprint

    patch = (await session.execute(select(PatchProposal))).scalar_one()
    patch.patch_content = patch.patch_content.replace("src/app.py", "evil.py")
    await session.commit()
    second_response = await client.post(endpoint, headers=headers)

    assert second_response.status_code == 200
    assert second_response.json()["outcome"] == "FAILED"
    runs = list((await session.execute(select(ValidationRun))).scalars().all())
    assert len(runs) == 2
    assert all(run.patch_fingerprint != old_fingerprint for run in runs if run.id != UUID(first_response.json()["validation_id"]))
    patch = (await session.execute(select(PatchProposal))).scalar_one()
    assert patch.status == PatchStatus.FAILED
