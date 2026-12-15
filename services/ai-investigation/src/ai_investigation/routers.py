"""Versioned API routes for the AI Investigation Service."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from ai_investigation.auth import get_authenticated_user
from ai_investigation.db.repositories.idempotency_repository import (
    InvestigationIdempotencyRepository,
)
from ai_investigation.db.repositories.investigation_repository import InvestigationRepository
from ai_investigation.db.repositories.investigation_attempt_repository import (
    InvestigationAttemptRepository,
)
from ai_investigation.db.models import InvestigationFailureCategory
from ai_investigation.evidence import EvidenceCollector, EvidenceItem
from ai_investigation.providers.exceptions import (
    AIProviderResponseError,
    AIProviderError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
)
from ai_investigation.providers.factory import create_investigation_provider
from ai_investigation.schemas import (
    InvestigationOutput,
    InvestigationRecordResponse,
    InvestigationRequest,
    InvestigationResponse,
)
from shared.config import get_settings


router = APIRouter(prefix="/api/v1/incidents", tags=["investigations"])
logger = logging.getLogger(__name__)
_SAFE_DRIVER_CODE = re.compile(r"[A-Za-z0-9_]{1,32}\Z")


def _database_diagnostic(exc: Exception) -> tuple[str, str, str]:
    """Return exception metadata without formatting SQL or driver messages."""
    driver_exc = getattr(exc, "orig", exc)
    driver_class = type(driver_exc).__name__
    driver_code = "unavailable"
    for attribute in ("sqlite_errorname", "sqlstate", "pgcode"):
        value = getattr(driver_exc, attribute, None)
        if isinstance(value, str) and _SAFE_DRIVER_CODE.fullmatch(value):
            driver_code = value
            break
    if driver_code == "unavailable":
        value = getattr(driver_exc, "sqlite_errorcode", None)
        if type(value) is int:
            driver_code = f"SQLITE_{value}"
    return type(exc).__name__, driver_class, driver_code


def _safe_log_id(value: str) -> str:
    """Keep untrusted request identifiers from injecting log content."""
    return value if re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", value) else "invalid"


def _request_fingerprint(incident_id: uuid.UUID, body: InvestigationRequest) -> str:
    canonical_request = {
        "incident_id": str(incident_id),
        "body": body.model_dump(mode="json", exclude_unset=False),
    }
    canonical_json = json.dumps(canonical_request, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def _expires_at() -> datetime:
    return datetime.now(timezone.utc) + timedelta(
        seconds=get_settings().idempotency_retention_seconds
    )


def _get_request_ids(request: Request) -> tuple[str, str]:
    return (
        getattr(request.state, "request_id", str(uuid.uuid4())),
        getattr(request.state, "correlation_id", str(uuid.uuid4())),
    )


async def _get_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    async with request.app.state.session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@router.post("/{incident_id}/investigations", response_model=InvestigationResponse)
async def investigate_incident(
    incident_id: str,
    body: InvestigationRequest,
    http_request: Request,
    session: Annotated[AsyncSession, Depends(_get_session)],
    subject: Annotated[str, Depends(get_authenticated_user)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    try:
        parsed_incident_id = uuid.UUID(incident_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="incident_id must be a valid UUID")

    request_id, correlation_id = _get_request_ids(http_request)

    idempotency_repository = InvestigationIdempotencyRepository(session)
    idempotency_record = None
    if idempotency_key:
        fingerprint = _request_fingerprint(parsed_incident_id, body)
        idempotency_record, owned = await idempotency_repository.claim(
            key=idempotency_key,
            fingerprint=fingerprint,
            expires_at=_expires_at(),
        )
        if not owned:
            if idempotency_record is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Unable to claim Idempotency-Key; retry with a new key",
                )
            if idempotency_record.request_fingerprint != fingerprint:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency-Key was already used with a different request",
                )
            if idempotency_record.execution_status.value == "COMPLETED":
                if idempotency_record.result_snapshot is None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Completed idempotent result is unavailable",
                    )
                return InvestigationResponse.model_validate(
                    idempotency_record.result_snapshot
                )
            if idempotency_record.execution_status.value == "FAILED":
                snapshot = idempotency_record.result_snapshot or {}
                raise HTTPException(
                    status_code=snapshot.get("status_code", status.HTTP_502_BAD_GATEWAY),
                    detail=snapshot.get("detail", "AI investigation failed"),
                )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A request with this Idempotency-Key is already processing",
            )

        # Persist the claim before remote work. If the process stops, retries
        # fail closed instead of creating duplicate investigations.
        await session.commit()

    settings = get_settings()
    incident = _IncidentView(str(parsed_incident_id), body, correlation_id)
    evidence_items = [
        EvidenceItem(
            evidence_type=item.evidence_type,
            evidence_reference=item.evidence_reference,
            evidence_metadata=item.evidence_metadata,
        )
        for item in body.evidence
    ]

    investigation_input = EvidenceCollector().collect(
        incident,
        evidence_items=evidence_items,
        inline_evidence=None,
        source_revision=body.source_revision,
    )

    configured_provider = str(getattr(settings.provider, "provider", "unknown"))[:100]
    configured_model = (
        str(getattr(settings.provider, "openai_model", "gpt-4"))[:100]
        if configured_provider.lower() == "openai"
        else ("deterministic-mock-v1" if configured_provider.lower() == "mock" else None)
    )
    attempt_repository = InvestigationAttemptRepository(session)
    attempt = None
    try:
        attempt = await attempt_repository.start(
            incident_id=parsed_incident_id,
            idempotency_record_id=(idempotency_record.id if idempotency_record else None),
            provider_name=configured_provider,
            model_name=configured_model,
            started_at=datetime.now(timezone.utc),
        )
        if idempotency_key and idempotency_record is not None:
            await idempotency_repository.attach_attempt(idempotency_record, attempt.id)
        # Durable before any provider construction or invocation.
        await session.commit()
    except Exception as exc:
        exception_class, driver_class, driver_code = _database_diagnostic(exc)
        logger.error(
            "Investigation persistence diagnostic request_id=%s correlation_id=%s "
            "stage=attempt_recording exception_class=%s driver_exception_class=%s "
            "driver_error_code=%s",
            _safe_log_id(request_id),
            _safe_log_id(correlation_id),
            exception_class,
            driver_class,
            driver_code,
        )
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to record investigation attempt",
        )

    async def fail_attempt(
        category: InvestigationFailureCategory,
        status_code: int,
        safe_message: str,
    ) -> None:
        try:
            await attempt_repository.fail(
                attempt,
                category=category,
                completed_at=datetime.now(timezone.utc),
            )
            if idempotency_key and idempotency_record is not None:
                await idempotency_repository.fail(
                    idempotency_record, attempt.id, status_code, safe_message
                )
            await session.commit()
        except Exception:
            await session.rollback()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to record investigation failure",
            )

    try:
        provider = create_investigation_provider(settings.provider)
        attempt.provider_name = str(getattr(provider, "provider_name", configured_provider))[:100]
        attempt.model_name = str(getattr(provider, "model_name", configured_model) or "")[:100] or None
        provider_result = await provider.investigate(investigation_input)
    except AIProviderResponseError:
        await fail_attempt(
            InvestigationFailureCategory.INVALID_RESPONSE,
            status.HTTP_502_BAD_GATEWAY,
            "AI provider response was invalid",
        )
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="AI provider response was invalid")
    except AIProviderTimeoutError:
        await fail_attempt(
            InvestigationFailureCategory.PROVIDER_TIMEOUT,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "AI provider timed out",
        )
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI provider unavailable")
    except AIProviderUnavailableError:
        await fail_attempt(
            InvestigationFailureCategory.PROVIDER_UNAVAILABLE,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "AI provider unavailable",
        )
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI provider unavailable")
    except AIProviderError:
        await fail_attempt(
            InvestigationFailureCategory.PROVIDER_ERROR,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "AI provider unavailable",
        )
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI provider unavailable")
    except Exception:
        await fail_attempt(
            InvestigationFailureCategory.PROVIDER_ERROR,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "AI provider unavailable",
        )
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI provider unavailable")

    try:
        provider_output = InvestigationOutput.model_validate(provider_result)
    except (ValidationError, TypeError, ValueError):
        await fail_attempt(
            InvestigationFailureCategory.INVALID_RESPONSE,
            status.HTTP_502_BAD_GATEWAY,
            "AI provider response was invalid",
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI provider response was invalid",
        )

    repository = InvestigationRepository(session)
    try:
        investigation = await repository.create_result(
            incident_id=parsed_incident_id,
            provider_name=provider_output.provider_name,
            model_name=provider_output.model_name,
            probable_root_cause=provider_output.probable_root_cause,
            confidence=provider_output.confidence,
            findings=provider_output.findings,
            recommendations=provider_output.recommended_actions,
            relevant_files=provider_output.relevant_files,
            potential_risks=provider_output.potential_risks,
            missing_information=provider_output.missing_information,
            requires_human_review=provider_output.requires_human_review,
            source_revision=body.source_revision,
            prompt_version=provider_output.prompt_version,
        )
        response = InvestigationResponse(
            investigation_id=str(investigation.id),
            incident_id=str(parsed_incident_id),
            probable_root_cause=investigation.probable_root_cause,
            confidence=investigation.confidence,
            findings=provider_output.findings,
            recommended_actions=provider_output.recommended_actions,
            relevant_files=provider_output.relevant_files,
            potential_risks=provider_output.potential_risks,
            missing_information=provider_output.missing_information,
            requires_human_review=provider_output.requires_human_review,
            provider_name=investigation.provider_name,
            model_name=investigation.model_name,
            prompt_version=investigation.prompt_version,
            request_id=request_id,
            correlation_id=correlation_id,
        )
        if idempotency_key and idempotency_record is not None:
            await idempotency_repository.complete(
                idempotency_record,
                investigation.id,
                attempt.id,
                response.model_dump(mode="json"),
            )
        await attempt_repository.succeed(
            attempt,
            investigation,
            prompt_version=provider_output.prompt_version,
            completed_at=datetime.now(timezone.utc),
        )
        await session.commit()
    except HTTPException:
        await session.rollback()
        raise
    except Exception:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist investigation",
        )

    return response


@router.get(
    "/{incident_id}/investigations/{investigation_id}",
    response_model=InvestigationRecordResponse,
)
async def get_investigation(
    incident_id: str,
    investigation_id: str,
    http_request: Request,
    session: Annotated[AsyncSession, Depends(_get_session)],
    subject: Annotated[str, Depends(get_authenticated_user)],
) -> InvestigationRecordResponse:
    try:
        parsed_incident_id = uuid.UUID(incident_id)
        parsed_investigation_id = uuid.UUID(investigation_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Investigation identifiers must be valid UUIDs",
        )
    investigation = await InvestigationRepository(session).get_by_incident_and_id(
        parsed_incident_id, parsed_investigation_id
    )
    if investigation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investigation not found",
        )
    if any(
        value is None
        for value in (
            investigation.findings,
            investigation.recommendations,
            investigation.relevant_files,
            investigation.potential_risks,
            investigation.missing_information,
            investigation.requires_human_review,
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Complete investigation findings are unavailable",
        )
    request_id, correlation_id = _get_request_ids(http_request)
    return InvestigationRecordResponse(
        investigation_id=str(investigation.id),
        incident_id=str(investigation.incident_id),
        source_revision=investigation.source_revision,
        probable_root_cause=investigation.probable_root_cause,
        confidence=investigation.confidence,
        findings=investigation.findings,
        recommended_actions=investigation.recommendations,
        relevant_files=investigation.relevant_files,
        potential_risks=investigation.potential_risks,
        missing_information=investigation.missing_information,
        requires_human_review=investigation.requires_human_review,
        provider_name=investigation.provider_name,
        model_name=investigation.model_name,
        prompt_version=investigation.prompt_version,
        request_id=request_id,
        correlation_id=correlation_id,
    )


class _IncidentView:
    def __init__(self, incident_id: str, request, correlation_id: str) -> None:
        self.incident_id = incident_id
        self.application_name = request.application_name
        self.environment = request.environment
        self.error_type = request.error_type
        self.error_message = request.error_message
        self.source = request.source
        self.correlation_id = correlation_id
