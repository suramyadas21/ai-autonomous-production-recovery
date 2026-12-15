"""Task 6 validation API outcome, persistence, and safety coverage."""

from __future__ import annotations

import asyncio
import subprocess
from collections.abc import AsyncGenerator
from pathlib import Path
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
from patch_validation.validation.routers import (
    get_source_snapshot_resolver,
    get_validation_runner,
    validate_patch,
)
from patch_validation.validation.runner import (
    CheckResult,
    ValidationCheckResults,
    ValidationContext,
    ValidationInfrastructureError,
)
from patch_validation.validation.source_snapshot import (
    SourceSnapshotError,
    SourceSnapshotResolver,
)
from shared.models.patch import PatchStatus
from shared.models.validation import ValidationFailureCategory, ValidationStatus

INCIDENT_ID = UUID("9a000000-0000-4000-8000-000000000001")
INVESTIGATION_ID = UUID("9a000000-0000-4000-8000-000000000002")


class MatchingInvestigationClient:
    def __init__(self, source_revision: str):
        self.source_revision = source_revision

    async def get_investigation(self, *args, **kwargs):
        return AIInvestigationRecord(
            investigation_id=str(INVESTIGATION_ID),
            incident_id=str(INCIDENT_ID),
            source_revision=self.source_revision,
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


@pytest.fixture
def trusted_source(tmp_path: Path) -> tuple[str, SourceSnapshotResolver, Path]:
    repository = tmp_path / "trusted-greenfield"
    repository.mkdir()
    subprocess.run(["git", "init", "--quiet", "-b", "main", str(repository)], check=True)
    subprocess.run(
        ["git", "-C", str(repository), "config", "user.email", "snapshot@example.invalid"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repository), "config", "user.name", "Snapshot Test"],
        check=True,
    )
    source_file = repository / "src" / "app.py"
    source_file.parent.mkdir(parents=True)
    source_file.write_text("def render(items):\n    return items[0]\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repository), "add", "src/app.py"], check=True)
    subprocess.run(
        ["git", "-C", str(repository), "commit", "--quiet", "-m", "trusted source"],
        check=True,
    )
    revision = subprocess.check_output(
        ["git", "-C", str(repository), "rev-parse", "HEAD"], text=True
    ).strip()
    resolver = SourceSnapshotResolver(
        repository,
        allowlisted_refs=("refs/heads/main",),
        snapshot_parent=tmp_path / "snapshots",
    )
    return revision, resolver, repository


@pytest_asyncio.fixture
async def patch_client(db_session: AsyncSession, monkeypatch, trusted_source):
    from shared.config import get_settings

    source_revision, source_resolver, source_repository = trusted_source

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
                source_revision=source_revision,
                prompt_version="mock-investigation-v1",
            ),
        ]
    )
    await db_session.commit()

    async def override_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_investigation_record_client] = (
        lambda: MatchingInvestigationClient(source_revision)
    )
    app.dependency_overrides[get_source_snapshot_resolver] = lambda: source_resolver
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://patch-validation"
        ) as client:
            yield client, db_session, source_revision, source_repository, source_resolver
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


class PassingRunner:
    is_available = True

    context: ValidationContext | None = None

    async def run(self, *, context: ValidationContext):
        self.context = context
        return ValidationCheckResults(
            unit=CheckResult(True, {"checks": 3}),
            integration=CheckResult(True, {"checks": 2}),
            contract=CheckResult(True, {"checks": 4}),
            security=CheckResult(True, {"findings": 0}),
        )


class FailingRunner:
    is_available = True

    async def run(self, *, context: ValidationContext):
        return ValidationCheckResults(
            unit=CheckResult(False, {"failed": 1}),
            integration=CheckResult(True, {}),
            contract=CheckResult(True, {}),
            security=CheckResult(True, {"findings": 0}),
        )


class TransientRunner:
    is_available = True

    snapshot_path: Path | None = None

    async def run(self, *, context: ValidationContext):
        self.snapshot_path = context.snapshot.path
        raise ValidationInfrastructureError("private infrastructure detail")


class WorkspaceSetupFailureRunner:
    is_available = True

    async def run(self, *, context: ValidationContext):
        raise ValidationInfrastructureError("Trusted workspace staging failed")


class TimeoutRunner:
    is_available = True

    snapshot_path: Path | None = None

    async def run(self, *, context: ValidationContext):
        self.snapshot_path = context.snapshot.path
        raise TimeoutError("worker timeout detail")


class CancellingRunner:
    is_available = True

    snapshot_path: Path | None = None

    async def run(self, *, context: ValidationContext):
        self.snapshot_path = context.snapshot.path
        raise asyncio.CancelledError


class UntrustedResolver:
    def resolve(self, **kwargs):
        raise SourceSnapshotError("UNKNOWN_REPOSITORY", "untrusted repository")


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


async def _generate_patch(client, source_revision: str):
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
            "source_revision": source_revision,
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
    client, session, source_revision, source_repository, source_resolver = patch_client
    runner = PassingRunner()
    app.dependency_overrides[get_validation_runner] = lambda: runner
    before = subprocess.check_output(
        ["git", "-C", str(source_repository), "status", "--porcelain=v1"], text=True
    )
    source_bytes = (source_repository / "src" / "app.py").read_bytes()
    proposal = await _generate_patch(client, source_revision)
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
    assert runner.context is not None
    assert runner.context.patch_id == proposal["patch_id"]
    assert runner.context.patch_version == proposal["patch_version"]
    assert runner.context.patch_fingerprint == run.patch_fingerprint
    assert runner.context.source_revision == source_revision
    assert runner.context.permitted_paths == ("src/app.py",)
    assert runner.context.snapshot.commit_sha == source_revision
    assert run.security_check_results["source_snapshot"]["source_snapshot_digest"] == (
        body["evidence"]["source_snapshot_digest"]
    )
    assert not runner.context.snapshot.path.exists()
    assert list(source_resolver.snapshot_parent.iterdir()) == []
    assert (source_repository / "src" / "app.py").read_bytes() == source_bytes
    after = subprocess.check_output(
        ["git", "-C", str(source_repository), "status", "--porcelain=v1"], text=True
    )
    assert after == before


@pytest.mark.asyncio
async def test_substantive_check_failure_is_persisted_and_patch_is_ineligible(
    patch_client,
):
    client, session, source_revision, *_ = patch_client
    proposal = await _generate_patch(client, source_revision)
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
    client, session, source_revision, *_ = patch_client
    proposal = await _generate_patch(client, source_revision)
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
    assert patch.status == PatchStatus.AWAITING_APPROVAL


@pytest.mark.asyncio
async def test_mismatched_revision_is_blocked_without_validation_run(patch_client):
    client, session, source_revision, *_ = patch_client
    proposal = await _generate_patch(client, source_revision)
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
    client, session, source_revision, _, source_resolver = patch_client
    proposal = await _generate_patch(client, source_revision)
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
    assert list(source_resolver.snapshot_parent.iterdir()) == []


@pytest.mark.asyncio
async def test_started_infrastructure_failure_is_abandoned_with_safe_details(
    patch_client,
):
    client, session, source_revision, _, source_resolver = patch_client
    proposal = await _generate_patch(client, source_revision)
    runner = TransientRunner()
    app.dependency_overrides[get_validation_runner] = lambda: runner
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
    assert runner.snapshot_path is not None and not runner.snapshot_path.exists()
    assert list(source_resolver.snapshot_parent.iterdir()) == []


@pytest.mark.asyncio
async def test_worker_workspace_setup_failure_is_abandoned_as_infrastructure(patch_client):
    client, session, source_revision, _, source_resolver = patch_client
    proposal = await _generate_patch(client, source_revision)
    app.dependency_overrides[get_validation_runner] = lambda: WorkspaceSetupFailureRunner()

    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "ABANDONED"
    assert body["validation_status"] == "ABANDONED"
    assert body["failure_category"] == "INFRASTRUCTURE_TRANSIENT"
    run = (await session.execute(select(ValidationRun))).scalar_one()
    assert run.validation_status == ValidationStatus.ABANDONED
    assert run.failure_category == ValidationFailureCategory.INFRASTRUCTURE_TRANSIENT
    assert await session.scalar(select(ValidationRun.id)) is not None
    assert list(source_resolver.snapshot_parent.iterdir()) == []


@pytest.mark.asyncio
async def test_modified_proposal_invalidates_old_pass_and_fails_integrity(
    patch_client,
):
    client, session, source_revision, *_ = patch_client
    proposal = await _generate_patch(client, source_revision)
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


@pytest.mark.asyncio
async def test_missing_commit_is_blocked_without_validation_run(patch_client):
    client, session, _, *_ = patch_client
    missing_revision = "f" * 40
    app.dependency_overrides[get_investigation_record_client] = (
        lambda: MatchingInvestigationClient(missing_revision)
    )
    proposal = await _generate_patch(client, missing_revision)

    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.status_code == 200
    assert response.json()["outcome"] == "BLOCKED"
    assert response.json()["validation_id"] is None
    assert await session.scalar(select(ValidationRun.id)) is None


@pytest.mark.asyncio
async def test_untrusted_source_repository_is_blocked_without_validation_run(patch_client):
    client, session, source_revision, *_ = patch_client
    proposal = await _generate_patch(client, source_revision)
    app.dependency_overrides[get_source_snapshot_resolver] = lambda: UntrustedResolver()

    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.status_code == 200
    assert response.json()["outcome"] == "BLOCKED"
    assert response.json()["validation_id"] is None
    assert await session.scalar(select(ValidationRun.id)) is None


@pytest.mark.asyncio
async def test_missing_source_resolver_configuration_is_blocked_without_run(patch_client):
    client, session, source_revision, *_ = patch_client
    proposal = await _generate_patch(client, source_revision)
    app.dependency_overrides[get_source_snapshot_resolver] = lambda: None

    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.json()["outcome"] == "BLOCKED"
    assert await session.scalar(select(ValidationRun.id)) is None


@pytest.mark.asyncio
async def test_invalid_persisted_permitted_paths_are_blocked_without_run(patch_client):
    client, session, source_revision, *_ = patch_client
    proposal = await _generate_patch(client, source_revision)
    patch = (await session.execute(select(PatchProposal))).scalar_one()
    patch.permitted_paths = ["../outside.py"]
    await session.commit()

    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.json()["outcome"] == "BLOCKED"
    assert await session.scalar(select(ValidationRun.id)) is None


@pytest.mark.asyncio
async def test_snapshot_integrity_failure_is_blocked_and_cleaned(patch_client):
    client, session, source_revision, _, resolver = patch_client
    proposal = await _generate_patch(client, source_revision)

    class TamperingResolver:
        def resolve(self, **kwargs):
            snapshot = resolver.resolve(**kwargs)
            (snapshot.path / "src" / "app.py").write_text("changed after digest\n")
            return snapshot

    app.dependency_overrides[get_source_snapshot_resolver] = lambda: TamperingResolver()
    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.json()["outcome"] == "BLOCKED"
    assert response.json()["validation_id"] is None
    assert await session.scalar(select(ValidationRun.id)) is None
    assert list(resolver.snapshot_parent.iterdir()) == []


@pytest.mark.asyncio
async def test_timeout_abandons_run_and_cleans_snapshot(patch_client):
    client, session, source_revision, _, resolver = patch_client
    proposal = await _generate_patch(client, source_revision)
    runner = TimeoutRunner()
    app.dependency_overrides[get_validation_runner] = lambda: runner

    response = await client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/patches/{proposal['patch_id']}/validations",
        headers={"Authorization": "Bearer patch-generation-test-service-key"},
    )

    assert response.json()["outcome"] == "ABANDONED"
    assert (await session.execute(select(ValidationRun))).scalar_one().validation_status == (
        ValidationStatus.ABANDONED
    )
    assert runner.snapshot_path is not None and not runner.snapshot_path.exists()
    assert list(resolver.snapshot_parent.iterdir()) == []


@pytest.mark.asyncio
async def test_cancellation_persists_abandoned_run_and_cleans_snapshot(patch_client):
    client, session, source_revision, _, resolver = patch_client
    proposal = await _generate_patch(client, source_revision)
    runner = CancellingRunner()
    patch_id = UUID(proposal["patch_id"])
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": f"/api/v1/incidents/{INCIDENT_ID}/patches/{patch_id}/validations",
            "headers": [],
            "query_string": b"",
            "server": ("testserver", 80),
            "client": ("testclient", 123),
            "scheme": "http",
            "http_version": "1.1",
            "state": {"request_id": "cancel-test", "correlation_id": "cancel-test"},
        }
    )

    with pytest.raises(asyncio.CancelledError):
        await validate_patch(
            INCIDENT_ID,
            patch_id,
            request,
            session,
            MatchingInvestigationClient(source_revision),
            runner,
            resolver,
        )

    run = (await session.execute(select(ValidationRun))).scalar_one()
    assert run.validation_status == ValidationStatus.ABANDONED
    assert run.failure_category == ValidationFailureCategory.INFRASTRUCTURE_TRANSIENT
    assert runner.snapshot_path is not None and not runner.snapshot_path.exists()
    assert list(resolver.snapshot_parent.iterdir()) == []
