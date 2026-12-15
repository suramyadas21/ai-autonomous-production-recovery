"""Unit coverage for patch proposal validation and persistence lifecycle."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import subprocess
from uuid import UUID

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from ai_investigation.db.models import Investigation
from core_api.db.models import Incident
from patch_validation.clients.ai_investigation import AIInvestigationRecord
from patch_validation.db.models import (
    PatchGenerationIdempotencyRecord,
    PatchIdempotencyStatus,
)
from patch_validation.db.repositories.patch_repository import PatchProposalRepository
from shared.models.patch import PatchStatus
from patch_validation.db.repositories.patch_idempotency_repository import (
    PatchGenerationIdempotencyRepository,
)
from patch_validation.main import app
from patch_validation.patch_generation.providers.exceptions import (
    PatchProviderTimeoutError,
    PatchProviderUnavailableError,
)
from patch_validation.patch_generation.providers.mock import MockPatchProvider
from patch_validation.patch_generation.routers import (
    get_investigation_record_client,
    get_session,
)
from patch_validation.patch_generation.schemas import (
    PatchGenerationRequest,
    validate_relative_file_path,
)
from patch_validation.patch_generation.routers import _request_fingerprint
from patch_validation.patch_generation.validation import (
    InvalidPatchOutputError,
    validate_patch_output,
)
from shared.config import get_settings

INCIDENT_ID = UUID("9a000000-0000-4000-8000-000000000001")
INVESTIGATION_ID = UUID("9a000000-0000-4000-8000-000000000002")
SERVICE_KEY = "patch-generation-test-service-key"
INVESTIGATION_SERVICE_KEY = "patch-investigation-test-service-key"
HEADERS = {
    "Authorization": f"Bearer {SERVICE_KEY}",
    "Idempotency-Key": "patch-idempotency-key-1",
    "X-Request-ID": "patch-request-1",
    "X-Correlation-ID": "patch-correlation-1",
}


def request_body() -> dict:
    return {
        "investigation_id": str(INVESTIGATION_ID),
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
    }


class FakeInvestigationRecordClient:
    async def get_investigation(
        self, incident_id, investigation_id, *, request_id, correlation_id
    ):
        payload = request_body()
        findings = payload["investigation_findings"]
        assert incident_id == str(INCIDENT_ID)
        assert investigation_id == str(INVESTIGATION_ID)
        assert request_id.startswith("patch-request")
        assert correlation_id == "patch-correlation-1"
        return AIInvestigationRecord(
            investigation_id=str(INVESTIGATION_ID),
            incident_id=str(INCIDENT_ID),
            source_revision="revision-1",
            probable_root_cause=findings["probable_root_cause"],
            confidence=findings["confidence"],
            findings=findings["findings"],
            recommended_actions=findings["recommended_actions"],
            relevant_files=findings["relevant_files"],
            potential_risks=findings["potential_risks"],
            missing_information=findings["missing_information"],
            requires_human_review=True,
            provider_name="mock",
            model_name="deterministic-mock-v1",
            prompt_version="mock-investigation-v1",
        )


@pytest_asyncio.fixture
async def patch_client(db_session: AsyncSession, monkeypatch):
    monkeypatch.setenv("PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR", SERVICE_KEY)
    monkeypatch.setenv(
        "AI_INVESTIGATION_KEY_PATCH_VALIDATION", INVESTIGATION_SERVICE_KEY
    )
    monkeypatch.setenv("AI_PROVIDER", "mock")
    get_settings.cache_clear()

    incident = Incident(
        id=INCIDENT_ID,
        application_name="demo-app",
        environment="test",
        error_type="rendering_failure",
        error_message="Rendering failed",
        source="frontend",
    )
    investigation = Investigation(
        id=INVESTIGATION_ID,
        incident_id=INCIDENT_ID,
        provider_name="mock",
        model_name="deterministic-mock-v1",
        probable_root_cause="Missing empty-state handling",
        confidence=0.7,
        findings=["The renderer assumes at least one item"],
        recommendations=["Handle the empty collection"],
        source_revision="revision-1",
        prompt_version="mock-investigation-v1",
    )
    db_session.add_all([incident, investigation])
    await db_session.commit()

    async def override_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_investigation_record_client] = (
        lambda: FakeInvestigationRecordClient()
    )
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://patch-validation"
    ) as client:
        yield client, db_session
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_mock_provider_is_deterministic_and_returns_structured_diff():
    request = PatchGenerationRequest.model_validate(request_body())
    provider = MockPatchProvider()

    first = await provider.generate_patch(request)
    second = await provider.generate_patch(request)

    assert first == second
    assert first.source_revision == request.source_revision
    assert first.patch_diff.startswith("diff --git a/src/app.py b/src/app.py")
    validate_patch_output(first, request, max_output_bytes=65536)


def dashboard_request() -> PatchGenerationRequest:
    project_root = Path(__file__).resolve().parents[3]
    source = project_root / "demo" / "sample-react-app" / "src" / "lib" / "dashboard-data.mjs"
    body = request_body()
    body["source_context"] = [
        {"path": "src/lib/dashboard-data.mjs", "content": source.read_text(encoding="utf-8")}
    ]
    return PatchGenerationRequest.model_validate(body)


@pytest.mark.asyncio
async def test_mock_provider_generates_null_and_undefined_dashboard_repair(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to syntax-check generated JavaScript")
    project_root = Path(__file__).resolve().parents[3]
    sample_app = project_root / "demo" / "sample-react-app"
    disposable_app = tmp_path / "sample-react-app"
    shutil.copytree(sample_app, disposable_app, ignore=shutil.ignore_patterns(".git"))

    generated = await MockPatchProvider().generate_patch(dashboard_request())
    assert "Proposed change from deterministic mock" not in generated.patch_diff
    assert "+  if (!data || !Array.isArray(data.items)) return [];" in generated.patch_diff
    assert "+  if (!data || !Array.isArray(data.items)) return false;" in generated.patch_diff
    assert "+  return data.items.length > 0;" in generated.patch_diff

    patch_file = tmp_path / "dashboard-fix.patch"
    patch_file.write_text(generated.patch_diff, encoding="utf-8")
    subprocess.run(["git", "init", "--quiet"], cwd=disposable_app, check=True)
    apply_result = subprocess.run(
        ["git", "apply", "--ignore-whitespace", str(patch_file)], cwd=disposable_app,
        capture_output=True, text=True,
    )
    assert apply_result.returncode == 0, apply_result.stderr

    fixed_module = disposable_app / "src" / "lib" / "dashboard-data.mjs"
    syntax_result = subprocess.run(
        [node, "--check", str(fixed_module)], capture_output=True, text=True
    )
    assert syntax_result.returncode == 0, syntax_result.stderr

    semantic_check = tmp_path / "dashboard-input-check.mjs"
    semantic_check.write_text(
        "import assert from 'node:assert/strict';\n"
        "import { extractDashboardItems, isDashboardReady } from './sample-react-app/src/lib/dashboard-data.mjs';\n"
        "for (const value of [null, undefined, {}, {items: null}]) {\n"
        "  assert.deepEqual(extractDashboardItems(value), []);\n"
        "  assert.equal(isDashboardReady(value), false);\n"
        "}\n"
        "const data = {items: [{id: '1', title: 'A', status: 'active', priority: 'high'}]};\n"
        "assert.deepEqual(extractDashboardItems(data), data.items);\n"
        "assert.equal(isDashboardReady(data), true);\n"
        "assert.equal(isDashboardReady({items: []}), false);\n",
        encoding="utf-8",
    )
    semantic_result = subprocess.run(
        [node, str(semantic_check)], cwd=tmp_path, capture_output=True, text=True
    )
    assert semantic_result.returncode == 0, semantic_result.stderr


@pytest.mark.asyncio
async def test_generated_dashboard_repair_passes_all_five_ssr_checks(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to run the React SSR checks")
    project_root = Path(__file__).resolve().parents[3]
    sample_app = project_root / "demo" / "sample-react-app"
    disposable_app = tmp_path / "sample-react-app"
    shutil.copytree(sample_app, disposable_app, ignore=shutil.ignore_patterns(".git"))

    generated = await MockPatchProvider().generate_patch(dashboard_request())
    patch_file = tmp_path / "dashboard-fix.patch"
    patch_file.write_text(generated.patch_diff, encoding="utf-8")
    subprocess.run(["git", "init", "--quiet"], cwd=disposable_app, check=True)
    apply_result = subprocess.run(
        ["git", "apply", "--ignore-whitespace", str(patch_file)], cwd=disposable_app,
        capture_output=True, text=True,
    )
    assert apply_result.returncode == 0, apply_result.stderr
    result = subprocess.run(
        [node, str(disposable_app / "test" / "render-check.mjs")],
        cwd=disposable_app, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert '"tests_run": 5' in result.stdout
    assert '"tests_passed": 5' in result.stdout
    assert '"tests_failed": 0' in result.stdout


@pytest.mark.asyncio
async def test_successful_generation_is_persisted_with_immutable_version_metadata(
    patch_client,
):
    client, session = patch_client
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )

    assert response.status_code == 201, response.text
    data = response.json()
    assert data["incident_id"] == str(INCIDENT_ID)
    assert data["investigation_id"] == str(INVESTIGATION_ID)
    assert data["patch_version"] == 1
    assert data["source_revision"] == "revision-1"
    assert data["generation_status"] == "COMPLETED"
    assert data["status"] == "AWAITING_APPROVAL"
    assert data["provider_name"] == "mock"
    assert data["model_name"] == "deterministic-mock-patch-v1"
    assert data["prompt_version"] == "mock-patch-generation-v1"
    assert data["request_id"] == "patch-request-1"
    assert data["correlation_id"] == "patch-correlation-1"
    assert "Proposed change from deterministic mock" in data["patch_diff"]

    fetched = await client.get(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{data['patch_id']}",
        headers=HEADERS,
    )
    assert fetched.status_code == 200
    assert fetched.json() == data

    second = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers={
            **HEADERS,
            "Idempotency-Key": "patch-idempotency-key-2",
            "X-Request-ID": "patch-request-2",
        },
        json=request_body(),
    )
    assert second.status_code == 201
    assert second.json()["patch_version"] == 2
    assert second.json()["status"] == "AWAITING_APPROVAL"
    versions = await PatchProposalRepository(session).list_by_incident(INCIDENT_ID)
    assert [item.version for item in versions] == [2, 1]
    assert versions[0].parent_patch_id == versions[1].id
    assert versions[1].patch_content == data["patch_diff"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("decision", "expected_status", "followup_decision"),
    [("APPROVE", "APPROVED", "REJECT"), ("REJECT", "REJECTED", "APPROVE")],
)
async def test_patch_decision_is_explicit_and_terminal(patch_client, decision, expected_status, followup_decision):
    client, session = patch_client
    generated = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )
    assert generated.status_code == 201
    patch_id = generated.json()["patch_id"]
    assert generated.json()["status"] == "AWAITING_APPROVAL"

    if decision == "APPROVE":
        patch = await PatchProposalRepository(session).get_by_id(UUID(patch_id))
        patch.status = PatchStatus.VALIDATED
        await session.commit()

    decided = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{patch_id}/approval",
        headers=HEADERS,
        json={"decision": decision, "operator_id": "operator-1"},
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == expected_status

    repeated = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{patch_id}/approval",
        headers=HEADERS,
        json={"decision": followup_decision, "operator_id": "operator-1"},
    )
    assert repeated.status_code == 409
    assert repeated.json()["detail"]


@pytest.mark.asyncio
async def test_unvalidated_patch_cannot_be_approved(patch_client):
    client, _session = patch_client
    generated = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )
    patch_id = generated.json()["patch_id"]
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{patch_id}/approval",
        headers=HEADERS,
        json={"decision": "APPROVE", "operator_id": "operator-1"},
    )
    assert response.status_code == 409
    assert "pass validation" in response.json()["detail"]


@pytest.mark.asyncio
async def test_patch_decision_route_requires_service_authentication(patch_client):
    client, _session = patch_client
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/00000000-0000-4000-8000-000000000004/approval",
        json={"decision": "APPROVE", "operator_id": "operator-1"},
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_same_key_same_payload_replays_success_without_provider_call(
    patch_client, monkeypatch
):
    client, session = patch_client
    calls = 0
    delegate = MockPatchProvider()

    class CountingProvider:
        provider_name = delegate.provider_name
        model_name = delegate.model_name
        prompt_version = delegate.prompt_version

        async def generate_patch(self, body):
            nonlocal calls
            calls += 1
            return await delegate.generate_patch(body)

    monkeypatch.setattr(
        "patch_validation.patch_generation.routers.create_patch_provider",
        lambda settings: CountingProvider(),
    )
    first = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )
    replay = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers={**HEADERS, "X-Request-ID": "patch-replay-request"},
        json=request_body(),
    )

    assert first.status_code == replay.status_code == 201
    assert replay.json() == first.json()
    assert calls == 1
    proposals = await PatchProposalRepository(session).list_by_incident(INCIDENT_ID)
    assert len(proposals) == 1


@pytest.mark.asyncio
async def test_same_key_changed_payload_returns_conflict_without_second_generation(
    patch_client, monkeypatch
):
    client, session = patch_client
    calls = 0
    delegate = MockPatchProvider()

    class CountingProvider:
        provider_name = delegate.provider_name
        model_name = delegate.model_name
        prompt_version = delegate.prompt_version

        async def generate_patch(self, body):
            nonlocal calls
            calls += 1
            return await delegate.generate_patch(body)

    monkeypatch.setattr(
        "patch_validation.patch_generation.routers.create_patch_provider",
        lambda settings: CountingProvider(),
    )
    first_body = request_body()
    first = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=first_body,
    )
    changed_body = request_body()
    changed_body["source_context"][0]["content"] += "# changed\n"
    conflict = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=changed_body,
    )

    assert first.status_code == 201
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "PATCH_IDEMPOTENCY_CONFLICT"
    assert calls == 1
    assert len(await PatchProposalRepository(session).list_by_incident(INCIDENT_ID)) == 1


@pytest.mark.asyncio
async def test_active_processing_key_returns_conflict_without_provider_call(
    patch_client, monkeypatch
):
    client, session = patch_client
    payload = PatchGenerationRequest.model_validate(request_body())
    record = PatchGenerationIdempotencyRecord(
        idempotency_key=HEADERS["Idempotency-Key"],
        operation_type=PatchGenerationIdempotencyRepository.OPERATION_GENERATE_PATCH,
        request_fingerprint=_request_fingerprint(INCIDENT_ID, payload),
        execution_status=PatchIdempotencyStatus.PROCESSING,
        processing_lease_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        result_expires_at=None,
    )
    session.add(record)
    await session.commit()
    monkeypatch.setattr(
        "patch_validation.patch_generation.routers.create_patch_provider",
        lambda settings: pytest.fail("provider must not run for an active claim"),
    )

    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PATCH_GENERATION_IN_PROGRESS"
    assert await PatchProposalRepository(session).get_latest_version(INCIDENT_ID) is None


@pytest.mark.asyncio
async def test_patch_idempotency_claim_uses_database_unique_constraint(
    db_session: AsyncSession,
):
    repository = PatchGenerationIdempotencyRepository(db_session)
    now = datetime.now(timezone.utc)
    first, first_owned = await repository.claim(
        key="concurrent-patch-claim",
        fingerprint="c" * 64,
        processing_lease_expires_at=now + timedelta(hours=1),
    )
    await db_session.commit()

    second, second_owned = await repository.claim(
        key="concurrent-patch-claim",
        fingerprint="c" * 64,
        processing_lease_expires_at=now + timedelta(hours=1),
    )

    assert first_owned is True
    assert second_owned is False
    assert first is not None and second is not None
    assert first.id == second.id
    assert second.execution_status == PatchIdempotencyStatus.PROCESSING


@pytest.mark.asyncio
async def test_expired_result_retention_does_not_reclaim_active_processing_claim(
    db_session: AsyncSession,
):
    now = datetime.now(timezone.utc)
    record = PatchGenerationIdempotencyRecord(
        idempotency_key="active-claim-expired-result",
        operation_type=PatchGenerationIdempotencyRepository.OPERATION_GENERATE_PATCH,
        request_fingerprint="a" * 64,
        execution_status=PatchIdempotencyStatus.PROCESSING,
        processing_lease_expires_at=now + timedelta(minutes=2),
        result_expires_at=now - timedelta(seconds=1),
    )
    db_session.add(record)
    await db_session.commit()
    old_token = record.claim_token

    claimed, owned = await PatchGenerationIdempotencyRepository(db_session).claim(
        key=record.idempotency_key,
        fingerprint=record.request_fingerprint,
        processing_lease_expires_at=now + timedelta(minutes=5),
    )

    assert owned is False
    assert claimed is not None
    assert claimed.execution_status == PatchIdempotencyStatus.PROCESSING
    assert claimed.claim_token == old_token


@pytest.mark.asyncio
async def test_expired_processing_lease_allows_atomic_stale_claim_recovery(
    db_session: AsyncSession,
):
    now = datetime.now(timezone.utc)
    record = PatchGenerationIdempotencyRecord(
        idempotency_key="stale-patch-claim",
        operation_type=PatchGenerationIdempotencyRepository.OPERATION_GENERATE_PATCH,
        request_fingerprint="b" * 64,
        execution_status=PatchIdempotencyStatus.PROCESSING,
        processing_lease_expires_at=now - timedelta(seconds=1),
        result_expires_at=None,
    )
    db_session.add(record)
    await db_session.commit()
    stale_token = record.claim_token

    recovered, owned = await PatchGenerationIdempotencyRepository(db_session).claim(
        key=record.idempotency_key,
        fingerprint=record.request_fingerprint,
        processing_lease_expires_at=now + timedelta(minutes=5),
    )

    assert owned is True
    assert recovered is not None
    assert recovered.execution_status == PatchIdempotencyStatus.PROCESSING
    assert recovered.claim_token != stale_token
    recovered_lease = recovered.processing_lease_expires_at
    assert recovered_lease is not None
    if recovered_lease.tzinfo is None:
        recovered_lease = recovered_lease.replace(tzinfo=timezone.utc)
    assert recovered_lease > now


@pytest.mark.asyncio
async def test_old_owner_cannot_complete_after_stale_claim_recovery(
    db_session: AsyncSession,
):
    now = datetime.now(timezone.utc)
    record = PatchGenerationIdempotencyRecord(
        idempotency_key="fenced-patch-claim",
        operation_type=PatchGenerationIdempotencyRepository.OPERATION_GENERATE_PATCH,
        request_fingerprint="d" * 64,
        execution_status=PatchIdempotencyStatus.PROCESSING,
        processing_lease_expires_at=now - timedelta(seconds=1),
        result_expires_at=None,
    )
    db_session.add(record)
    await db_session.commit()
    stale_token = record.claim_token
    repository = PatchGenerationIdempotencyRepository(db_session)
    recovered, owned = await repository.claim(
        key=record.idempotency_key,
        fingerprint=record.request_fingerprint,
        processing_lease_expires_at=now + timedelta(minutes=5),
    )
    assert owned is True and recovered is not None

    old_attach = await repository.attach_attempt(
        record,
        stale_token,
        UUID("9a000000-0000-4000-8000-000000000087"),
    )
    old_complete = await repository.complete(
        record,
        stale_token,
        UUID("9a000000-0000-4000-8000-000000000088"),
        {"status_code": 201, "body": {"old": True}},
        now + timedelta(days=1),
    )
    await db_session.commit()
    current = await repository.get(record.idempotency_key)

    assert old_attach is False
    assert old_complete is False
    assert current is not None
    assert current.execution_status == PatchIdempotencyStatus.PROCESSING
    assert current.claim_token == recovered.claim_token
    assert current.result_snapshot is None


@pytest.mark.asyncio
async def test_expired_lease_with_attached_attempt_stays_locked_for_reconciliation(
    patch_client, monkeypatch
):
    client, session = patch_client
    path = f"/api/v1/incidents/{INCIDENT_ID}/patches"
    first = await client.post(path, headers=HEADERS, json=request_body())
    assert first.status_code == 201
    record = await PatchGenerationIdempotencyRepository(session).get(
        HEADERS["Idempotency-Key"]
    )
    assert record is not None
    old_token = record.claim_token
    record.execution_status = PatchIdempotencyStatus.PROCESSING
    record.result_expires_at = None
    record.processing_lease_expires_at = datetime.now(timezone.utc) - timedelta(
        seconds=1
    )
    record.result_reference = None
    record.result_snapshot = None
    await session.commit()
    monkeypatch.setattr(
        "patch_validation.patch_generation.routers.create_patch_provider",
        lambda settings: pytest.fail("provider must not run for an attached stale attempt"),
    )

    response = await client.post(path, headers=HEADERS, json=request_body())

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PATCH_GENERATION_IN_PROGRESS"
    assert record.claim_token == old_token


@pytest.mark.asyncio
async def test_expired_same_key_reclaims_claim_and_preserves_proposal_history(
    patch_client,
):
    client, session = patch_client
    path = f"/api/v1/incidents/{INCIDENT_ID}/patches"
    first = await client.post(path, headers=HEADERS, json=request_body())
    assert first.status_code == 201
    old_patch_id = first.json()["patch_id"]

    record = await PatchGenerationIdempotencyRepository(session).get(
        HEADERS["Idempotency-Key"]
    )
    assert record is not None
    record.result_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await session.commit()

    retry = await client.post(path, headers=HEADERS, json=request_body())
    assert retry.status_code == 201
    assert retry.json()["patch_id"] != old_patch_id
    assert retry.json()["patch_version"] == 2
    history = await PatchProposalRepository(session).list_by_incident(INCIDENT_ID)
    assert [proposal.version for proposal in history] == [2, 1]
    assert str(history[1].id) == old_patch_id
    assert history[0].parent_patch_id == history[1].id


def test_patch_request_fingerprint_covers_incident_and_generation_inputs():
    baseline = PatchGenerationRequest.model_validate(request_body())
    fingerprint = _request_fingerprint(INCIDENT_ID, baseline)
    changed_incident = UUID("9a000000-0000-4000-8000-000000000099")
    assert _request_fingerprint(changed_incident, baseline) != fingerprint

    for mutate in (
        lambda body: body.update(investigation_id="9a000000-0000-4000-8000-000000000099"),
        lambda body: body.update(source_revision="revision-2"),
        lambda body: body.update(source_context_reference="source-snapshot-2"),
        lambda body: body["source_context"][0].update(content="different source"),
        lambda body: body["investigation_findings"].update(findings=["different finding"]),
    ):
        changed = request_body()
        mutate(changed)
        assert _request_fingerprint(
            INCIDENT_ID, PatchGenerationRequest.model_validate(changed)
        ) != fingerprint


@pytest.mark.asyncio
async def test_malformed_provider_output_is_rejected_and_failed_status_persisted(
    patch_client, monkeypatch
):
    client, session = patch_client

    class IncompleteProvider:
        provider_name = "test"
        model_name = "test-model"
        prompt_version = "test-prompt"

        async def generate_patch(self, request):
            return {
                "patch_diff": "credential=SYN_SENTINEL",
                "source_revision": request.source_revision,
            }

    monkeypatch.setattr(
        "patch_validation.patch_generation.routers.create_patch_provider",
        lambda settings: IncompleteProvider(),
    )
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )

    assert response.status_code == 502
    assert response.json()["error"]["message"] == "AI provider returned an invalid patch proposal"
    assert "SYN_SENTINEL" not in response.text
    patches = await PatchProposalRepository(patch_client[1]).list_by_incident(INCIDENT_ID)
    assert patches[0].generation_status.value == "FAILED"
    assert patches[0].status.value == "FAILED"
    assert patches[0].patch_content is None


@pytest.mark.asyncio
async def test_initial_persistence_failure_prevents_provider_invocation(
    patch_client, monkeypatch
):
    client, session = patch_client

    async def fail_create(*args, **kwargs):
        raise RuntimeError("credential=SYN_SENTINEL")

    monkeypatch.setattr(PatchProposalRepository, "create", fail_create)
    monkeypatch.setattr(
        "patch_validation.patch_generation.routers.create_patch_provider",
        lambda settings: pytest.fail("provider must not run before persistence"),
    )
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "PATCH_PERSISTENCE_FAILED"
    assert "SYN_SENTINEL" not in response.text
    record = await PatchGenerationIdempotencyRepository(session).get(
        HEADERS["Idempotency-Key"]
    )
    assert record is not None
    assert record.execution_status == PatchIdempotencyStatus.FAILED
    replay = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )
    assert replay.status_code == response.status_code
    assert replay.json() == response.json()


@pytest.mark.asyncio
async def test_mismatched_persisted_investigation_context_is_rejected_before_generation(
    patch_client, monkeypatch
):
    client, session = patch_client

    class MismatchedInvestigationClient:
        async def get_investigation(self, *args, **kwargs):
            return AIInvestigationRecord(
                investigation_id=str(INVESTIGATION_ID),
                incident_id="9a000000-0000-4000-8000-000000000099",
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
                model_name="mock",
                prompt_version="mock",
            )

    monkeypatch.setattr(
        "patch_validation.patch_generation.routers.create_patch_provider",
        lambda settings: pytest.fail("provider must not run for mismatched investigation"),
    )
    # Replace only the verifier dependency for this request.
    monkeypatch.setitem(
        app.dependency_overrides,
        get_investigation_record_client,
        lambda: MismatchedInvestigationClient(),
    )
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INVESTIGATION_CONTEXT_MISMATCH"
    assert await PatchProposalRepository(session).get_latest_version(INCIDENT_ID) is None


@pytest.mark.asyncio
async def test_missing_persisted_source_revision_is_safe_and_durable(
    patch_client, monkeypatch
):
    client, session = patch_client

    class MissingRevisionInvestigationClient:
        async def get_investigation(self, *args, **kwargs):
            return AIInvestigationRecord(
                investigation_id=str(INVESTIGATION_ID),
                incident_id=str(INCIDENT_ID),
                source_revision=None,
                probable_root_cause="Missing empty-state handling",
                confidence=0.7,
                findings=["The renderer assumes at least one item"],
                recommended_actions=["Handle the empty collection"],
                relevant_files=["src/app.py"],
                potential_risks=[],
                missing_information=[],
                requires_human_review=True,
                provider_name="mock",
                model_name="mock",
                prompt_version="mock",
            )

    monkeypatch.setattr(
        "patch_validation.patch_generation.routers.create_patch_provider",
        lambda settings: pytest.fail("provider must not run without persisted revision"),
    )
    monkeypatch.setitem(
        app.dependency_overrides,
        get_investigation_record_client,
        lambda: MissingRevisionInvestigationClient(),
    )

    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PATCH_SOURCE_REVISION_UNAVAILABLE"
    assert response.json()["error"]["message"] == (
        "Persisted investigation has no source revision"
    )
    assert await PatchProposalRepository(session).get_latest_version(INCIDENT_ID) is None
    record = await PatchGenerationIdempotencyRepository(session).get(
        HEADERS["Idempotency-Key"]
    )
    assert record is not None
    assert record.execution_status == PatchIdempotencyStatus.FAILED
    replay = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers={**HEADERS, "X-Request-ID": "missing-revision-replay"},
        json=request_body(),
    )
    assert replay.status_code == response.status_code
    assert replay.json() == response.json()


@pytest.mark.asyncio
async def test_different_persisted_source_revision_is_rejected_before_generation(
    patch_client, monkeypatch
):
    client, session = patch_client

    class DifferentRevisionInvestigationClient:
        async def get_investigation(self, *args, **kwargs):
            return AIInvestigationRecord(
                investigation_id=str(INVESTIGATION_ID),
                incident_id=str(INCIDENT_ID),
                source_revision="revision-from-investigation",
                probable_root_cause="Missing empty-state handling",
                confidence=0.7,
                findings=["The renderer assumes at least one item"],
                recommended_actions=["Handle the empty collection"],
                relevant_files=["src/app.py"],
                potential_risks=[],
                missing_information=[],
                requires_human_review=True,
                provider_name="mock",
                model_name="mock",
                prompt_version="mock",
            )

    monkeypatch.setattr(
        "patch_validation.patch_generation.routers.create_patch_provider",
        lambda settings: pytest.fail("provider must not run for revision mismatch"),
    )
    monkeypatch.setitem(
        app.dependency_overrides,
        get_investigation_record_client,
        lambda: DifferentRevisionInvestigationClient(),
    )

    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PATCH_SOURCE_REVISION_CONFLICT"
    assert response.json()["error"]["message"] == (
        "Source revision does not match persisted investigation"
    )
    assert await PatchProposalRepository(session).get_latest_version(INCIDENT_ID) is None
    record = await PatchGenerationIdempotencyRepository(session).get(
        HEADERS["Idempotency-Key"]
    )
    assert record is not None
    assert record.execution_status == PatchIdempotencyStatus.FAILED


@pytest.mark.asyncio
async def test_success_persistence_failure_keeps_only_in_progress_proposal(
    patch_client, monkeypatch
):
    client, session = patch_client
    original_commit = session.commit
    commit_count = 0
    provider_calls = 0
    delegate = MockPatchProvider()

    class CountingProvider:
        provider_name = delegate.provider_name
        model_name = delegate.model_name
        prompt_version = delegate.prompt_version

        async def generate_patch(self, body):
            nonlocal provider_calls
            provider_calls += 1
            return await delegate.generate_patch(body)

    monkeypatch.setattr(
        "patch_validation.patch_generation.routers.create_patch_provider",
        lambda settings: CountingProvider(),
    )

    async def fail_completed_commit():
        nonlocal commit_count
        commit_count += 1
        if commit_count == 4:
            raise RuntimeError("provider response=SYN_SENTINEL")
        await original_commit()

    monkeypatch.setattr(session, "commit", fail_completed_commit)
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "PATCH_PERSISTENCE_FAILED"
    assert "SYN_SENTINEL" not in response.text

    monkeypatch.setattr(session, "commit", original_commit)
    latest = await PatchProposalRepository(session).get_latest_version(INCIDENT_ID)
    assert latest is not None
    assert latest.generation_status.value == "IN_PROGRESS"
    assert latest.patch_content is None
    record = await PatchGenerationIdempotencyRepository(session).get(
        HEADERS["Idempotency-Key"]
    )
    assert record is not None
    assert record.execution_status == PatchIdempotencyStatus.PROCESSING
    replay = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )
    assert replay.status_code == 409
    assert replay.json()["error"]["code"] == "PATCH_GENERATION_IN_PROGRESS"
    assert provider_calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider_error", "expected_status", "expected_code", "expected_message"),
    [
        (
            PatchProviderTimeoutError("api_key=SYN_SENTINEL"),
            503,
            "PATCH_PROVIDER_TIMEOUT",
            "AI provider timed out",
        ),
        (
            PatchProviderUnavailableError("api_key=SYN_SENTINEL"),
            503,
            "PATCH_PROVIDER_UNAVAILABLE",
            "AI provider unavailable",
        ),
    ],
)
async def test_provider_failures_are_safe_and_persist_failed_status(
    patch_client,
    monkeypatch,
    provider_error,
    expected_status,
    expected_code,
    expected_message,
):
    client, session = patch_client
    calls = 0

    class FailingProvider:
        provider_name = "test"
        model_name = "test-model"
        prompt_version = "test-prompt"

        async def generate_patch(self, request):
            nonlocal calls
            calls += 1
            raise provider_error

    monkeypatch.setattr(
        "patch_validation.patch_generation.routers.create_patch_provider",
        lambda settings: FailingProvider(),
    )
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers=HEADERS,
        json=request_body(),
    )
    assert response.status_code == expected_status
    assert response.json()["error"]["code"] == expected_code
    assert response.json()["error"]["message"] == expected_message
    assert "SYN_SENTINEL" not in response.text
    replay = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches",
        headers={**HEADERS, "X-Request-ID": "patch-replay-request"},
        json=request_body(),
    )
    assert replay.status_code == response.status_code
    assert replay.json() == response.json()
    assert calls == 1

    failed = await client.get(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/"
        f"{(await PatchProposalRepository(session).get_latest_version(INCIDENT_ID)).id}",
        headers=HEADERS,
    )
    assert failed.status_code == 200
    assert failed.json()["generation_status"] == "FAILED"
    assert failed.json()["patch_diff"] is None


def test_patch_output_rejects_source_revision_mismatch_and_unsupported_paths():
    request = PatchGenerationRequest.model_validate(request_body())
    provider = MockPatchProvider()

    valid_diff = (
        "diff --git a/src/app.py b/src/app.py\n"
        "--- a/src/app.py\n"
        "+++ b/src/app.py\n"
        "@@ -1 +1,2 @@\n"
        "-old\n"
        "+new\n"
        "+extra\n"
    )
    from patch_validation.patch_generation.schemas import PatchGenerationOutput

    with pytest.raises(InvalidPatchOutputError, match="source revision"):
        validate_patch_output(
            PatchGenerationOutput(
                description="proposal",
                patch_diff=valid_diff,
                source_revision="different-revision",
            ),
            request,
            max_output_bytes=65536,
        )

    unsafe_diff = valid_diff.replace("src/app.py", "../outside.py")
    with pytest.raises(InvalidPatchOutputError):
        validate_patch_output(
            PatchGenerationOutput(
                description="proposal",
                patch_diff=unsafe_diff,
                source_revision=request.source_revision,
            ),
            request,
            max_output_bytes=65536,
        )
    with pytest.raises(InvalidPatchOutputError, match="size limit"):
        validate_patch_output(
            PatchGenerationOutput(
                description="proposal",
                patch_diff=valid_diff,
                source_revision=request.source_revision,
            ),
            request,
            max_output_bytes=10,
        )
    with pytest.raises(ValueError):
        validate_relative_file_path("../outside.py")
    assert provider is not None
