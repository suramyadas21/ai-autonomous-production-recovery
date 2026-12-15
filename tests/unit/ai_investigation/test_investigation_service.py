"""Unit and in-process API tests for AI Investigation persistence and idempotency."""

from __future__ import annotations

import os
import logging
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_investigation.db.models import (
    Investigation,
    InvestigationAttempt,
    InvestigationAttemptStatus,
    InvestigationFailureCategory,
    InvestigationIdempotencyRecord,
    InvestigationIdempotencyStatus,
)
from ai_investigation.db.repositories.idempotency_repository import (
    InvestigationIdempotencyRepository,
)
from ai_investigation.db.repositories.investigation_repository import InvestigationRepository
from ai_investigation.main import app
from ai_investigation.providers.exceptions import (
    AIProviderResponseError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
)
from ai_investigation.routers import _get_session, _request_fingerprint
from ai_investigation.schemas import InvestigationRequest


TEST_KEY = "ai-investigation-test-key"
os.environ["AI_INVESTIGATION_TEST_OPERATOR_KEY"] = TEST_KEY
INCIDENT_ID = "9a000000-0000-4000-8000-000000000001"


def investigation_request_body(source_revision: str | None = None) -> dict:
    return {
        "application_name": "demo-web-app",
        "environment": "local",
        "error_type": "rendering_failure",
        "error_message": "Dashboard failed to render",
        "source": "frontend",
        "evidence": [
            {
                "evidence_type": "log",
                "evidence_reference": "console log",
                "evidence_metadata": {
                    "route": "/dashboard",
                    "api_key": "EVIDENCE_SENTINEL",
                },
            }
        ],
        "source_revision": source_revision,
    }


@pytest_asyncio.fixture
async def investigation_client(db_session: AsyncSession):
    async def override_session(request: Request):
        yield db_session

    app.dependency_overrides[_get_session] = override_session
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        yield client

    app.dependency_overrides.clear()


def auth_headers(**extra: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TEST_KEY}", **extra}


def test_investigation_request_requires_incident_context():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        InvestigationRequest()


@pytest.mark.asyncio
async def test_investigation_persists_structured_lists(db_session: AsyncSession):
    repository = InvestigationRepository(db_session)
    investigation = await repository.create_result(
        incident_id=uuid.UUID(INCIDENT_ID),
        provider_name="mock",
        model_name="deterministic-mock-v1",
        probable_root_cause="Unable to determine a definitive root cause",
        confidence=0.5,
        findings=["No definitive cause found"],
        recommendations=["Collect additional evidence"],
        relevant_files=["src/app.py"],
        potential_risks=["May affect empty state"],
        missing_information=[],
        requires_human_review=True,
        source_revision="test-revision",
        prompt_version="mock-investigation-v1",
    )

    assert investigation.id is not None
    await db_session.refresh(investigation)
    assert investigation.findings == ["No definitive cause found"]
    assert investigation.recommendations == ["Collect additional evidence"]
    assert investigation.relevant_files == ["src/app.py"]
    assert investigation.potential_risks == ["May affect empty state"]
    assert investigation.missing_information == []
    assert investigation.requires_human_review is True


@pytest.mark.asyncio
async def test_persisted_findings_are_retrievable_without_idempotency_snapshot(
    db_session: AsyncSession, investigation_client: AsyncClient
):
    headers = auth_headers(**{"Idempotency-Key": "result-snapshot-removal"})
    created = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body("retained-revision"),
        headers=headers,
    )
    assert created.status_code == 200
    investigation_id = created.json()["investigation_id"]

    idempotency_record = (
        await db_session.execute(
            select(InvestigationIdempotencyRecord).where(
                InvestigationIdempotencyRecord.idempotency_key
                == "result-snapshot-removal"
            )
        )
    ).scalar_one()
    idempotency_record.result_snapshot = None
    await db_session.commit()

    fetched = await investigation_client.get(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations/{investigation_id}",
        headers=auth_headers(),
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["relevant_files"] == []
    assert fetched.json()["potential_risks"] == [
        "Confidence is limited without sufficient evidence"
    ]
    assert fetched.json()["missing_information"] == []
    assert fetched.json()["requires_human_review"] is True
    assert fetched.json()["source_revision"] == "retained-revision"


@pytest.mark.asyncio
async def test_investigation_read_never_uses_another_investigations_snapshot(
    db_session: AsyncSession, investigation_client: AsyncClient
):
    repository = InvestigationRepository(db_session)
    first = await repository.create(
        incident_id=uuid.UUID(INCIDENT_ID),
        provider_name="mock",
        model_name="mock-v1",
        probable_root_cause="First cause",
        confidence=0.4,
        findings=["First finding"],
        recommendations=["First action"],
        relevant_files=["src/first.py"],
        potential_risks=["First risk"],
        missing_information=["First missing detail"],
        requires_human_review=True,
        source_revision="revision-first",
        prompt_version="mock-v1",
    )
    second = await repository.create(
        incident_id=uuid.UUID(INCIDENT_ID),
        provider_name="mock",
        model_name="mock-v1",
        probable_root_cause="Second cause",
        confidence=0.9,
        findings=["Second finding"],
        recommendations=["Second action"],
        relevant_files=["src/second.py"],
        potential_risks=["Second risk"],
        missing_information=[],
        requires_human_review=False,
        source_revision="revision-second",
        prompt_version="mock-v1",
    )
    now = datetime.now(timezone.utc)
    reclaimed_record = InvestigationIdempotencyRecord(
        idempotency_key="reclaimed-investigation-key",
        operation_type=InvestigationIdempotencyRepository.OPERATION_INVESTIGATE,
        request_fingerprint="a" * 64,
        execution_status=InvestigationIdempotencyStatus.COMPLETED,
        result_reference=second.id,
        result_snapshot={
            "findings": ["Second finding"],
            "recommended_actions": ["Second action"],
            "relevant_files": ["src/second.py"],
            "potential_risks": ["Second risk"],
            "missing_information": [],
            "requires_human_review": False,
        },
        expires_at=now + timedelta(days=1),
    )
    db_session.add(reclaimed_record)
    await db_session.flush()
    db_session.add_all(
        [
            InvestigationAttempt(
                incident_id=uuid.UUID(INCIDENT_ID),
                idempotency_record_id=reclaimed_record.id,
                status=InvestigationAttemptStatus.SUCCEEDED,
                investigation_id=first.id,
                started_at=now - timedelta(minutes=2),
            ),
            InvestigationAttempt(
                incident_id=uuid.UUID(INCIDENT_ID),
                idempotency_record_id=reclaimed_record.id,
                status=InvestigationAttemptStatus.SUCCEEDED,
                investigation_id=second.id,
                started_at=now,
            ),
        ]
    )
    await db_session.commit()

    fetched = await investigation_client.get(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations/{first.id}",
        headers=auth_headers(),
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["probable_root_cause"] == "First cause"
    assert fetched.json()["findings"] == ["First finding"]
    assert fetched.json()["relevant_files"] == ["src/first.py"]
    assert fetched.json()["potential_risks"] == ["First risk"]


@pytest.mark.asyncio
async def test_historical_incomplete_investigation_fails_safely(
    db_session: AsyncSession, investigation_client: AsyncClient
):
    old_record = Investigation(
        incident_id=uuid.UUID(INCIDENT_ID),
        provider_name="legacy-provider",
        model_name="legacy-model",
        probable_root_cause="Legacy cause",
        confidence=None,
        findings=["Legacy finding"],
        recommendations=["Legacy action"],
        relevant_files=None,
        potential_risks=None,
        missing_information=None,
        requires_human_review=None,
        source_revision=None,
        prompt_version=None,
    )
    db_session.add(old_record)
    await db_session.commit()

    fetched = await investigation_client.get(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations/{old_record.id}",
        headers=auth_headers(),
    )
    assert fetched.status_code == 409
    assert fetched.json()["error"] == {
        "code": "CONFLICT",
        "message": "Complete investigation findings are unavailable",
    }
    assert "Legacy cause" not in fetched.text


@pytest.mark.asyncio
async def test_investigation_api_success_and_correlation_propagation(
    db_session: AsyncSession, investigation_client: AsyncClient,
):
    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body("test-revision"),
        headers=auth_headers(
            **{"X-Request-ID": "request-test", "X-Correlation-ID": "correlation-test"}
        ),
    )

    assert response.status_code == 200, response.text
    assert response.json()["correlation_id"] == "correlation-test"
    assert response.headers["x-correlation-id"] == "correlation-test"
    attempt = (await db_session.execute(select(InvestigationAttempt))).scalar_one()
    assert attempt.status == InvestigationAttemptStatus.SUCCEEDED
    assert attempt.investigation_id is not None
    assert attempt.started_at is not None and attempt.completed_at is not None

@pytest.mark.asyncio
async def test_investigation_api_requires_authentication(investigation_client: AsyncClient):
    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body(),
    )

    assert response.status_code == 401
    assert TEST_KEY not in response.text


@pytest.mark.asyncio
async def test_investigation_api_rejects_invalid_incident_uuid(
    investigation_client: AsyncClient,
):
    response = await investigation_client.post(
        "/api/v1/incidents/not-a-uuid/investigations",
        json=investigation_request_body(),
        headers=auth_headers(),
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_investigation_api_rejects_missing_incident_context(
    investigation_client: AsyncClient,
):
    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json={},
        headers=auth_headers(),
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_provider_failure_is_safe(
    db_session: AsyncSession, monkeypatch, investigation_client: AsyncClient
):
    async def fail(request):
        raise AIProviderUnavailableError("credential=test-provider-secret")

    monkeypatch.setattr(
        "ai_investigation.routers.create_investigation_provider",
        lambda settings: SimpleProvider(fail),
    )

    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body(),
        headers=auth_headers(),
    )

    assert response.status_code == 503
    assert "test-provider-secret" not in response.text
    assert "EVIDENCE_SENTINEL" not in response.text
    attempt = (await db_session.execute(select(InvestigationAttempt))).scalar_one()
    assert attempt.status == InvestigationAttemptStatus.FAILED
    assert attempt.failure_category == InvestigationFailureCategory.PROVIDER_UNAVAILABLE
    assert attempt.failure_message == "AI provider unavailable"
    assert "test-provider-secret" not in str(attempt.failure_message)
    assert "EVIDENCE_SENTINEL" not in str(attempt.failure_message)


@pytest.mark.asyncio
async def test_invalid_provider_response_is_rejected_without_leaking_payload(
    db_session: AsyncSession, monkeypatch, investigation_client: AsyncClient
):
    async def invalid_result(request):
        return {"probable_root_cause": "test-only-provider-output-secret"}

    monkeypatch.setattr(
        "ai_investigation.routers.create_investigation_provider",
        lambda settings: SimpleProvider(invalid_result),
    )

    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body(),
        headers=auth_headers(),
    )

    assert response.status_code == 502
    assert "test-only-provider-output-secret" not in response.text
    attempt = (await db_session.execute(select(InvestigationAttempt))).scalar_one()
    assert attempt.status == InvestigationAttemptStatus.FAILED
    assert attempt.failure_category == InvestigationFailureCategory.INVALID_RESPONSE
    assert attempt.failure_message == "AI provider response was invalid"
    assert "test-only-provider-output-secret" not in str(attempt.failure_message)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "category"),
    [
        (AIProviderTimeoutError("timeout credential=SYN_SENTINEL"), InvestigationFailureCategory.PROVIDER_TIMEOUT),
        (AIProviderUnavailableError("unavailable raw-secret"), InvestigationFailureCategory.PROVIDER_UNAVAILABLE),
        (AIProviderResponseError("raw response synthetic-output"), InvestigationFailureCategory.INVALID_RESPONSE),
    ],
)
async def test_provider_error_categories_are_durable_and_safe(
    db_session: AsyncSession,
    monkeypatch,
    investigation_client: AsyncClient,
    error,
    category,
):
    async def fail(request):
        raise error

    monkeypatch.setattr(
        "ai_investigation.routers.create_investigation_provider",
        lambda settings: SimpleProvider(fail),
    )

    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body(),
        headers=auth_headers(),
    )

    assert response.status_code in {502, 503}
    assert "SYN_SENTINEL" not in response.text
    assert "raw-secret" not in response.text
    assert "synthetic-output" not in response.text
    attempt = (await db_session.execute(select(InvestigationAttempt))).scalar_one()
    assert attempt.status == InvestigationAttemptStatus.FAILED
    assert attempt.failure_category == category
    assert attempt.failure_message in {"AI provider response was invalid", "AI provider unavailable", "AI provider timed out"}


@pytest.mark.asyncio
async def test_unexpected_provider_exception_is_recorded_with_fixed_safe_message(
    db_session: AsyncSession, monkeypatch, investigation_client: AsyncClient
):
    async def fail(request):
        raise RuntimeError("provider-token=raw-unexpected-secret")

    monkeypatch.setattr(
        "ai_investigation.routers.create_investigation_provider",
        lambda settings: SimpleProvider(fail),
    )
    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body(),
        headers=auth_headers(),
    )

    assert response.status_code == 503
    assert "raw-unexpected-secret" not in response.text
    attempt = (await db_session.execute(select(InvestigationAttempt))).scalar_one()
    assert attempt.failure_category == InvestigationFailureCategory.PROVIDER_ERROR
    assert attempt.failure_message == "AI provider unavailable"


@pytest.mark.asyncio
async def test_database_persistence_failure_is_safe(
    monkeypatch, investigation_client: AsyncClient
):
    async def fail_create(self, **kwargs):
        raise RuntimeError("test-only-database-error-secret")

    monkeypatch.setattr(InvestigationRepository, "create", fail_create)

    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body(),
        headers=auth_headers(),
    )

    assert response.status_code == 500
    assert "test-only-database-error-secret" not in response.text
    assert "EVIDENCE_SENTINEL" not in response.text


@pytest.mark.asyncio
async def test_attempt_persistence_failure_prevents_provider_invocation(
    monkeypatch, investigation_client: AsyncClient
):
    called = False

    async def should_not_run(request):
        nonlocal called
        called = True
        raise AssertionError("provider should not run")

    monkeypatch.setattr(
        "ai_investigation.routers.create_investigation_provider",
        lambda settings: SimpleProvider(should_not_run),
    )

    async def fail_start(self, **kwargs):
        raise RuntimeError("synthetic-database-secret")

    monkeypatch.setattr(
        "ai_investigation.routers.InvestigationAttemptRepository.start", fail_start
    )
    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body(),
        headers=auth_headers(),
    )

    assert response.status_code == 500
    assert "synthetic-database-secret" not in response.text
    assert called is False


@pytest.mark.asyncio
async def test_attempt_persistence_diagnostic_is_sanitized_and_includes_safe_driver_code(
    monkeypatch, investigation_client: AsyncClient, caplog
):
    class SQLiteDriverError(Exception):
        sqlite_errorcode = 19
        sqlite_errorname = "SQLITE_CONSTRAINT"

    async def fail_start(self, **kwargs):
        from sqlalchemy.exc import IntegrityError

        raise IntegrityError(
            "INSERT contains RAW_SQL_SENTINEL",
            {"parameter": "RAW_PARAMETER_SENTINEL"},
            SQLiteDriverError("RAW_DRIVER_MESSAGE_SENTINEL"),
        )

    monkeypatch.setattr(
        "ai_investigation.routers.InvestigationAttemptRepository.start", fail_start
    )
    headers = auth_headers(
        **{
            "X-Request-ID": "diagnostic-request-1",
            "X-Correlation-ID": "diagnostic-correlation-1",
        }
    )

    with caplog.at_level(logging.ERROR, logger="ai_investigation.routers"):
        response = await investigation_client.post(
            f"/api/v1/incidents/{INCIDENT_ID}/investigations",
            json=investigation_request_body(),
            headers=headers,
        )

    assert response.status_code == 500
    assert "diagnostic-request-1" in caplog.text
    assert "diagnostic-correlation-1" in caplog.text
    assert "stage=attempt_recording" in caplog.text
    assert "exception_class=IntegrityError" in caplog.text
    assert "driver_exception_class=SQLiteDriverError" in caplog.text
    assert "driver_error_code=SQLITE_CONSTRAINT" in caplog.text
    assert "RAW_SQL_SENTINEL" not in caplog.text
    assert "RAW_PARAMETER_SENTINEL" not in caplog.text
    assert "RAW_DRIVER_MESSAGE_SENTINEL" not in caplog.text


@pytest.mark.asyncio
async def test_success_persistence_failure_keeps_processing_attempt_for_reconciliation(
    db_session: AsyncSession, monkeypatch, investigation_client: AsyncClient
):
    provider_called = False

    class CountingProvider:
        provider_name = "test-provider"
        model_name = "test-model"

        async def investigate(self, request):
            nonlocal provider_called
            provider_called = True
            from ai_investigation.providers.mock import MockAIProvider

            return await MockAIProvider().investigate(request)

    async def fail_create(self, **kwargs):
        raise RuntimeError("database raw secret")

    monkeypatch.setattr(
        "ai_investigation.routers.create_investigation_provider",
        lambda settings: CountingProvider(),
    )
    monkeypatch.setattr(InvestigationRepository, "create", fail_create)
    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body(),
        headers=auth_headers(),
    )

    assert response.status_code == 500
    assert "database raw secret" not in response.text
    assert provider_called is True
    attempt = (await db_session.execute(select(InvestigationAttempt))).scalar_one()
    assert attempt.status == InvestigationAttemptStatus.PROCESSING
    assert attempt.investigation_id is None


@pytest.mark.asyncio
async def test_idempotency_same_key_same_request_replays_exact_result(
    db_session: AsyncSession, investigation_client: AsyncClient,
):
    headers = auth_headers(**{"Idempotency-Key": "idem-replay-1"})
    path = f"/api/v1/incidents/{INCIDENT_ID}/investigations"
    first = await investigation_client.post(
        path, json=investigation_request_body("revision-a"), headers=headers
    )
    attempts_after_first = len(
        (await db_session.execute(select(InvestigationAttempt))).scalars().all()
    )
    replay = await investigation_client.post(
        path, json=investigation_request_body("revision-a"), headers=headers
    )

    assert first.status_code == replay.status_code == 200
    assert first.json() == replay.json()
    assert len((await db_session.execute(select(InvestigationAttempt))).scalars().all()) == attempts_after_first
    records = (await db_session.execute(select(InvestigationAttempt))).scalars().all()
    assert len(records) == 1


@pytest.mark.asyncio
async def test_idempotency_same_key_different_request_returns_conflict(
    investigation_client: AsyncClient,
):
    headers = auth_headers(**{"Idempotency-Key": "idem-conflict-1"})
    path = f"/api/v1/incidents/{INCIDENT_ID}/investigations"
    first = await investigation_client.post(
        path, json=investigation_request_body("revision-a"), headers=headers
    )
    conflict = await investigation_client.post(
        path, json=investigation_request_body("revision-b"), headers=headers
    )

    assert first.status_code == 200
    assert conflict.status_code == 409


@pytest.mark.asyncio
async def test_idempotency_failure_replays_and_new_key_creates_new_attempt(
    db_session: AsyncSession, monkeypatch, investigation_client: AsyncClient
):
    calls = 0

    async def fail(request):
        nonlocal calls
        calls += 1
        raise AIProviderUnavailableError("raw-secret")

    monkeypatch.setattr(
        "ai_investigation.routers.create_investigation_provider",
        lambda settings: SimpleProvider(fail),
    )
    path = f"/api/v1/incidents/{INCIDENT_ID}/investigations"
    first = await investigation_client.post(
        path, json=investigation_request_body(), headers=auth_headers(**{"Idempotency-Key": "failed-replay-key"})
    )
    replay = await investigation_client.post(
        path, json=investigation_request_body(), headers=auth_headers(**{"Idempotency-Key": "failed-replay-key"})
    )

    assert first.status_code == replay.status_code == 503
    assert first.json()["error"] == replay.json()["error"]
    assert calls == 1
    failed_record = (
        await db_session.execute(
            select(InvestigationIdempotencyRecord).where(
                InvestigationIdempotencyRecord.idempotency_key == "failed-replay-key"
            )
        )
    ).scalar_one()
    assert failed_record.execution_status == InvestigationIdempotencyStatus.FAILED
    assert failed_record.attempt_reference is not None
    assert "raw-secret" not in str(failed_record.result_snapshot)

    retry = await investigation_client.post(
        path, json=investigation_request_body(), headers=auth_headers(**{"Idempotency-Key": "failed-retry-new-key"})
    )
    assert retry.status_code == 503
    assert calls == 2
    attempts = (await db_session.execute(select(InvestigationAttempt))).scalars().all()
    assert len(attempts) == 2
    assert all(item.status == InvestigationAttemptStatus.FAILED for item in attempts)


@pytest.mark.asyncio
async def test_expired_idempotency_reclaim_preserves_prior_attempt_history(
    db_session: AsyncSession,
    monkeypatch,
    investigation_client: AsyncClient,
):
    async def fail(request):
        raise AIProviderUnavailableError("raw provider secret")

    monkeypatch.setattr(
        "ai_investigation.routers.create_investigation_provider",
        lambda settings: SimpleProvider(fail),
    )
    path = f"/api/v1/incidents/{INCIDENT_ID}/investigations"
    headers = auth_headers(**{"Idempotency-Key": "expired-failure-key"})
    first = await investigation_client.post(path, json=investigation_request_body(), headers=headers)
    assert first.status_code == 503

    record = (
        await db_session.execute(
            select(InvestigationIdempotencyRecord).where(
                InvestigationIdempotencyRecord.idempotency_key == "expired-failure-key"
            )
        )
    ).scalar_one()
    old_attempt_id = record.attempt_reference
    record.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db_session.commit()

    from ai_investigation.providers.mock import MockAIProvider

    monkeypatch.setattr(
        "ai_investigation.routers.create_investigation_provider",
        lambda settings: MockAIProvider(),
    )
    replay = await investigation_client.post(path, json=investigation_request_body(), headers=headers)

    assert replay.status_code == 200
    attempts = (
        await db_session.execute(
            select(InvestigationAttempt)
            .where(InvestigationAttempt.idempotency_record_id == record.id)
            .order_by(InvestigationAttempt.started_at)
        )
    ).scalars().all()
    assert len(attempts) == 2
    old_attempt = next(item for item in attempts if item.id == old_attempt_id)
    new_attempt = next(item for item in attempts if item.id != old_attempt_id)
    assert old_attempt.status == InvestigationAttemptStatus.FAILED
    assert new_attempt.status == InvestigationAttemptStatus.SUCCEEDED


@pytest.mark.asyncio
async def test_failure_records_exclude_provider_secrets_and_raw_evidence(
    db_session: AsyncSession, monkeypatch, investigation_client: AsyncClient
):
    async def fail(request):
        raise RuntimeError("credential=PROV_SENTINEL")

    monkeypatch.setattr(
        "ai_investigation.routers.create_investigation_provider",
        lambda settings: SimpleProvider(fail),
    )
    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body(),
        headers=auth_headers(**{"Idempotency-Key": "safe-failure-record"}),
    )
    assert response.status_code == 503

    attempt = (await db_session.execute(select(InvestigationAttempt))).scalar_one()
    record = (await db_session.execute(select(InvestigationIdempotencyRecord))).scalar_one()
    persisted_failure = repr(
        {
            "category": attempt.failure_category.value,
            "message": attempt.failure_message,
            "snapshot": record.result_snapshot,
            "provider": attempt.provider_name,
            "model": attempt.model_name,
        }
    )
    assert "PROV_SENTINEL" not in persisted_failure
    assert "EVIDENCE_SENTINEL" not in persisted_failure
    assert attempt.failure_message == "AI provider unavailable"


@pytest.mark.asyncio
async def test_idempotency_processing_key_returns_conflict(
    db_session: AsyncSession,
    investigation_client: AsyncClient,
):
    request_body = InvestigationRequest.model_validate(investigation_request_body())
    repository = InvestigationIdempotencyRepository(db_session)
    await repository.claim(
        key="idem-already-processing",
        fingerprint=_request_fingerprint(uuid.UUID(INCIDENT_ID), request_body),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    await db_session.commit()

    response = await investigation_client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/investigations",
        json=investigation_request_body(),
        headers=auth_headers(**{"Idempotency-Key": "idem-already-processing"}),
    )

    assert response.status_code == 409
    assert not (await db_session.execute(select(InvestigationAttempt))).scalars().all()


@pytest.mark.asyncio
async def test_different_idempotency_keys_create_separate_investigations(
    investigation_client: AsyncClient,
):
    path = f"/api/v1/incidents/{INCIDENT_ID}/investigations"
    first = await investigation_client.post(
        path,
        json=investigation_request_body("revision-a"),
        headers=auth_headers(**{"Idempotency-Key": "idem-distinct-1"}),
    )
    second = await investigation_client.post(
        path,
        json=investigation_request_body("revision-a"),
        headers=auth_headers(**{"Idempotency-Key": "idem-distinct-2"}),
    )

    assert first.status_code == second.status_code == 200
    assert first.json()["investigation_id"] != second.json()["investigation_id"]


@pytest.mark.asyncio
async def test_idempotency_claim_uses_database_unique_constraint(
    db_session: AsyncSession,
):
    repository = InvestigationIdempotencyRepository(db_session)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    first, first_owned = await repository.claim(
        key="idem-claim-test",
        fingerprint="a" * 64,
        expires_at=expires_at,
    )
    second, second_owned = await repository.claim(
        key="idem-claim-test",
        fingerprint="a" * 64,
        expires_at=expires_at,
    )

    assert first_owned is True
    assert second_owned is False
    assert first is not None
    assert second is not None
    assert second.execution_status == InvestigationIdempotencyStatus.PROCESSING


class SimpleProvider:
    def __init__(self, investigate):
        self._investigate = investigate

    async def investigate(self, request):
        return await self._investigate(request)
