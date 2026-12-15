"""Patch proposal generation API owned by the Patch and Validation Service."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import JSONResponse

from patch_validation.auth import require_recovery_orchestrator
from patch_validation.clients.ai_investigation import (
    AIInvestigationRecord,
    AIInvestigationRecordClient,
    AIInvestigationRecordClientError,
    AIInvestigationRecordNotFoundError,
)
from patch_validation.db.models import PatchProposal, PatchIdempotencyStatus
from patch_validation.db.repositories.patch_idempotency_repository import (
    PatchGenerationIdempotencyRepository,
    PatchIdempotencyOwnershipLostError,
)
from patch_validation.db.repositories.patch_repository import PatchProposalRepository
from patch_validation.patch_generation.providers.exceptions import (
    PatchProviderError,
    PatchProviderResponseError,
    PatchProviderTimeoutError,
    PatchProviderUnavailableError,
)
from patch_validation.patch_generation.providers.factory import create_patch_provider
from patch_validation.patch_generation.schemas import (
    PatchGenerationOutput,
    PatchGenerationRequest,
    PatchGenerationResponse,
)
from patch_validation.patch_generation.validation import (
    InvalidPatchOutputError,
    validate_patch_output,
)
from shared.config import get_settings
from shared.contracts.errors import ErrorDetail, ErrorResponse
from shared.models.patch import GenerationStatus, PatchStatus
from shared.models.incident import ApprovalDecision

router = APIRouter(prefix="/api/v1/incidents", tags=["patch-generation"])


class PatchApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: ApprovalDecision
    operator_id: str = Field(min_length=1, max_length=255)


def get_investigation_record_client() -> AIInvestigationRecordClient:
    settings = get_settings()
    if not settings.ai_investigation_patch_validation_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Investigation verification is not configured",
        )
    return AIInvestigationRecordClient(
        base_url=settings.ai_investigation_url,
        service_key=settings.ai_investigation_patch_validation_key,
    )


async def get_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    async with request.app.state.session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def _request_ids(request: Request) -> tuple[str, str]:
    return request.state.request_id, request.state.correlation_id


def _failure_response(
    request: Request, status_code: int, code: str, message: str
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=_error_body(request, code, message),
    )


def _error_body(request: Request, code: str, message: str) -> dict:
    request_id, correlation_id = _request_ids(request)
    error = ErrorResponse(
        error=ErrorDetail(code=code, message=message),
        request_id=request_id,
        correlation_id=correlation_id,
    )
    return error.model_dump(mode="json")


def _request_fingerprint(incident_id: uuid.UUID, body: PatchGenerationRequest) -> str:
    canonical_request = {
        "incident_id": str(incident_id),
        "investigation_id": str(body.investigation_id),
        "source_revision": body.source_revision,
        "source_context_reference": body.source_context_reference,
        "source_context": [item.model_dump(mode="json") for item in body.source_context],
        "investigation_findings": body.investigation_findings.model_dump(mode="json"),
    }
    canonical_json = json.dumps(
        canonical_request, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def _expires_at() -> datetime:
    return datetime.now(timezone.utc) + timedelta(
        seconds=get_settings().idempotency_retention_seconds
    )


def _processing_lease_expires_at(settings) -> datetime:
    # The lease exceeds the provider's configured timeout and all configured
    # SDK retries, with 60 seconds for local validation and persistence work.
    provider_budget = settings.provider.openai_timeout * (
        settings.provider.openai_max_retries + 1
    ) + 60
    lease_seconds = max(settings.patch_generation_processing_lease_seconds, provider_budget)
    return datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)


async def _lost_claim_response(
    session: AsyncSession,
    repository: PatchGenerationIdempotencyRepository,
    record_id: uuid.UUID,
    request: Request,
) -> JSONResponse:
    await session.rollback()
    current = await repository.get_by_id(record_id)
    if (
        current is not None
        and current.execution_status
        in (PatchIdempotencyStatus.COMPLETED, PatchIdempotencyStatus.FAILED)
    ):
        return _replay_snapshot(current.result_snapshot, request)
    return _failure_response(
        request,
        409,
        "PATCH_GENERATION_IN_PROGRESS",
        "Patch generation claim ownership changed; retry with the same key",
    )


def _replay_snapshot(snapshot: dict | None, request: Request) -> JSONResponse:
    if (
        not isinstance(snapshot, dict)
        or not isinstance(snapshot.get("status_code"), int)
        or not isinstance(snapshot.get("body"), dict)
    ):
        return _failure_response(
            request,
            409,
            "PATCH_IDEMPOTENT_RESULT_UNAVAILABLE",
            "Stored patch generation result is unavailable",
        )
    return JSONResponse(status_code=snapshot["status_code"], content=snapshot["body"])


async def _mark_failed(
    session: AsyncSession,
    patch: PatchProposal | None,
    idempotency_repository: PatchGenerationIdempotencyRepository,
    idempotency_record,
    request: Request,
    status_code: int,
    code: str,
    message: str,
    provider_name: str | None,
    model_name: str | None,
    prompt_version: str | None,
    claim_token: uuid.UUID,
) -> JSONResponse:
    if patch is not None:
        patch.generation_status = GenerationStatus.FAILED
        patch.status = PatchStatus.FAILED
        patch.provider_name = provider_name or patch.provider_name
        patch.model_name = model_name or patch.model_name
        patch.prompt_version = prompt_version or patch.prompt_version
        patch.updated_at = datetime.now(timezone.utc)
    body = _error_body(request, code, message)
    owned = await idempotency_repository.fail(
        idempotency_record,
        claim_token,
        patch.id if patch is not None else None,
        {"status_code": status_code, "body": body},
        _expires_at(),
    )
    if not owned:
        raise PatchIdempotencyOwnershipLostError
    await session.commit()
    return JSONResponse(status_code=status_code, content=body)


def _response(
    patch: PatchProposal,
    request_id: str,
    correlation_id: str,
) -> PatchGenerationResponse:
    return PatchGenerationResponse(
        patch_id=patch.id,
        incident_id=patch.incident_id,
        investigation_id=patch.investigation_id,
        patch_version=patch.version,
        source_revision=patch.source_revision,
        generation_status=patch.generation_status.value,
        status=patch.status.value,
        description=patch.description,
        patch_diff=patch.patch_content,
        risk_level=patch.risk_level,
        provider_name=patch.provider_name,
        model_name=patch.model_name,
        prompt_version=patch.prompt_version,
        request_id=request_id,
        correlation_id=correlation_id,
    )


@router.post(
    "/{incident_id}/patches",
    response_model=PatchGenerationResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_recovery_orchestrator)],
)
async def generate_patch(
    incident_id: uuid.UUID,
    body: PatchGenerationRequest,
    request: Request,
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=1, max_length=512)
    ],
    session: Annotated[AsyncSession, Depends(get_session)],
    investigation_client: Annotated[
        AIInvestigationRecordClient, Depends(get_investigation_record_client)
    ],
) -> PatchGenerationResponse | JSONResponse:
    request_id, correlation_id = _request_ids(request)
    settings = get_settings()
    serialized_request = json.dumps(
        body.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    if len(serialized_request) > settings.provider.patch_generation_max_input_bytes:
        return _failure_response(
            request, 413, "PATCH_REQUEST_TOO_LARGE", "Patch generation request exceeds size limit"
        )

    idempotency_repository = PatchGenerationIdempotencyRepository(session)
    fingerprint = _request_fingerprint(incident_id, body)
    try:
        idempotency_record, owned = await idempotency_repository.claim(
            key=idempotency_key,
            fingerprint=fingerprint,
            processing_lease_expires_at=_processing_lease_expires_at(settings),
        )
        if not owned:
            if idempotency_record is None:
                return _failure_response(
                    request,
                    409,
                    "PATCH_IDEMPOTENCY_CONFLICT",
                    "Unable to claim Idempotency-Key; use a new key",
                )
            if idempotency_record.request_fingerprint != fingerprint:
                return _failure_response(
                    request,
                    409,
                    "PATCH_IDEMPOTENCY_CONFLICT",
                    "Idempotency-Key was already used with a different request",
                )
            if idempotency_record.execution_status == PatchIdempotencyStatus.COMPLETED:
                return _replay_snapshot(idempotency_record.result_snapshot, request)
            if idempotency_record.execution_status == PatchIdempotencyStatus.FAILED:
                return _replay_snapshot(idempotency_record.result_snapshot, request)
            return _failure_response(
                request,
                409,
                "PATCH_GENERATION_IN_PROGRESS",
                "A request with this Idempotency-Key is already processing",
            )
        # Commit the unique claim before proposal setup and provider invocation.
        await session.commit()
    except Exception:
        await session.rollback()
        return _failure_response(
            request,
            500,
            "PATCH_PERSISTENCE_FAILED",
            "Patch generation claim could not be recorded",
        )

    provider_name = settings.provider.provider.strip().lower()[:100]
    claim_token = idempotency_record.claim_token
    model_name = (
        settings.provider.openai_model[:100]
        if provider_name == "openai"
        else ("deterministic-mock-patch-v1" if provider_name == "mock" else None)
    )

    async def persist_safe_failure(
        status_code: int,
        code: str,
        message: str,
        *,
        patch: PatchProposal | None = None,
        failure_provider_name: str | None = provider_name,
        failure_model_name: str | None = model_name,
        failure_prompt_version: str | None = None,
    ) -> JSONResponse:
        try:
            return await _mark_failed(
                session,
                patch,
                idempotency_repository,
                idempotency_record,
                request,
                status_code,
                code,
                message,
                failure_provider_name,
                failure_model_name,
                failure_prompt_version,
                claim_token,
            )
        except PatchIdempotencyOwnershipLostError:
            return await _lost_claim_response(
                session,
                idempotency_repository,
                idempotency_record.id,
                request,
            )
        except Exception:
            await session.rollback()
            return _failure_response(
                request,
                500,
                "PATCH_PERSISTENCE_FAILED",
                "Patch failure could not be recorded",
            )

    try:
        investigation_record = await investigation_client.get_investigation(
            str(incident_id),
            str(body.investigation_id),
            request_id=request_id,
            correlation_id=correlation_id,
        )
    except AIInvestigationRecordNotFoundError:
        return await persist_safe_failure(
            404,
            "INVESTIGATION_NOT_FOUND",
            "Investigation not found for incident",
        )
    except AIInvestigationRecordClientError:
        return await persist_safe_failure(
            503,
            "INVESTIGATION_SOURCE_UNAVAILABLE",
            "Investigation source unavailable",
        )
    if not investigation_record.source_revision:
        return await persist_safe_failure(
            409,
            "PATCH_SOURCE_REVISION_UNAVAILABLE",
            "Persisted investigation has no source revision",
        )
    if investigation_record.source_revision != body.source_revision:
        return await persist_safe_failure(
            409,
            "PATCH_SOURCE_REVISION_CONFLICT",
            "Source revision does not match persisted investigation",
        )
    if not _request_matches_investigation(
        incident_id, body, investigation_record
    ):
        return await persist_safe_failure(
            409,
            "INVESTIGATION_CONTEXT_MISMATCH",
            "Investigation findings or source revision do not match the persisted investigation",
        )

    repository = PatchProposalRepository(session)
    latest = await repository.get_latest_version(incident_id)
    version = latest.version + 1 if latest else 1
    patch = None
    try:
        patch = await repository.create(
            incident_id=incident_id,
            investigation_id=body.investigation_id,
            version=version,
            source_revision=body.source_revision,
            permitted_paths=[item.path for item in body.source_context],
            generation_status=GenerationStatus.PENDING,
            status=PatchStatus.GENERATING,
            provider_name=provider_name,
            model_name=model_name,
            parent_patch_id=latest.id if latest else None,
        )
        attached = await idempotency_repository.attach_attempt(
            idempotency_record,
            claim_token,
            patch.id,
        )
        if not attached:
            return await _lost_claim_response(
                session,
                idempotency_repository,
                idempotency_record.id,
                request,
            )
        patch.generation_status = GenerationStatus.IN_PROGRESS
        await session.commit()
    except Exception:
        await session.rollback()
        try:
            persisted_patch = (
                await repository.get_by_id(patch.id) if patch is not None else None
            )
            idempotency_record = await idempotency_repository.get(idempotency_key)
            if idempotency_record is not None:
                return await _mark_failed(
                    session,
                    persisted_patch,
                    idempotency_repository,
                    idempotency_record,
                    request,
                    500,
                    "PATCH_PERSISTENCE_FAILED",
                    "Patch generation status could not be recorded",
                    provider_name,
                    model_name,
                    None,
                    claim_token,
                )
        except PatchIdempotencyOwnershipLostError:
            return await _lost_claim_response(
                session,
                idempotency_repository,
                idempotency_record.id,
                request,
            )
        except Exception:
            await session.rollback()
        return _failure_response(
            request, 500, "PATCH_PERSISTENCE_FAILED", "Patch generation status could not be recorded"
        )

    provider = None

    async def persist_provider_failure(
        status_code: int, code: str, message: str
    ) -> JSONResponse:
        return await persist_safe_failure(
            status_code,
            code,
            message,
            patch=patch,
            failure_provider_name=getattr(provider, "provider_name", provider_name),
            failure_model_name=getattr(provider, "model_name", model_name),
            failure_prompt_version=getattr(provider, "prompt_version", None),
        )

    try:
        renewed = await idempotency_repository.renew_processing_lease(
            idempotency_record,
            claim_token,
            _processing_lease_expires_at(settings),
        )
        if not renewed:
            return await _lost_claim_response(
                session,
                idempotency_repository,
                idempotency_record.id,
                request,
            )
        await session.commit()
    except Exception:
        await session.rollback()
        return _failure_response(
            request,
            500,
            "PATCH_PERSISTENCE_FAILED",
            "Patch generation ownership could not be renewed",
        )

    try:
        provider = create_patch_provider(settings.provider)
        provider_result = await provider.generate_patch(body)
        output = PatchGenerationOutput.model_validate(provider_result)
        validate_patch_output(
            output,
            body,
            max_output_bytes=settings.provider.patch_generation_max_output_bytes,
        )
    except (PatchProviderResponseError, ValidationError, TypeError, ValueError):
        return await persist_provider_failure(
            502,
            "PATCH_PROVIDER_RESPONSE_INVALID",
            "AI provider returned an invalid patch proposal",
        )
    except PatchProviderTimeoutError:
        return await persist_provider_failure(
            503, "PATCH_PROVIDER_TIMEOUT", "AI provider timed out"
        )
    except (PatchProviderUnavailableError, PatchProviderError):
        return await persist_provider_failure(
            503, "PATCH_PROVIDER_UNAVAILABLE", "AI provider unavailable"
        )
    except Exception:
        return await persist_provider_failure(
            503, "PATCH_PROVIDER_UNAVAILABLE", "AI provider unavailable"
        )

    patch.description = output.description
    patch.patch_content = output.patch_diff
    patch.source_revision = body.source_revision
    patch.risk_level = output.risk_level
    patch.provider_name = provider.provider_name
    patch.model_name = provider.model_name
    patch.prompt_version = provider.prompt_version
    patch.generation_status = GenerationStatus.COMPLETED
    patch.status = PatchStatus.AWAITING_APPROVAL
    patch.updated_at = datetime.now(timezone.utc)
    success_response = _response(patch, request_id, correlation_id)
    try:
        completed = await idempotency_repository.complete(
            idempotency_record,
            claim_token,
            patch.id,
            {
                "status_code": status.HTTP_201_CREATED,
                "body": success_response.model_dump(mode="json"),
            },
            _expires_at(),
        )
        if not completed:
            return await _lost_claim_response(
                session,
                idempotency_repository,
                idempotency_record.id,
                request,
            )
        await session.commit()
    except PatchIdempotencyOwnershipLostError:
        return await _lost_claim_response(
            session,
            idempotency_repository,
            idempotency_record.id,
            request,
        )
    except Exception:
        await session.rollback()
        return _failure_response(
            request,
            500,
            "PATCH_PERSISTENCE_FAILED",
            "Patch proposal could not be recorded",
        )
    return success_response


def _request_matches_investigation(
    incident_id: uuid.UUID,
    body: PatchGenerationRequest,
    record: AIInvestigationRecord,
) -> bool:
    findings = body.investigation_findings
    return (
        record.incident_id == str(incident_id)
        and record.investigation_id == str(body.investigation_id)
        and record.probable_root_cause == findings.probable_root_cause
        and record.confidence == findings.confidence
        and record.findings == findings.findings
        and record.recommended_actions == findings.recommended_actions
        and record.relevant_files == findings.relevant_files
        and record.potential_risks == findings.potential_risks
        and record.missing_information == findings.missing_information
    )


@router.get(
    "/{incident_id}/patches/{patch_id}",
    response_model=PatchGenerationResponse,
    dependencies=[Depends(require_recovery_orchestrator)],
)
async def get_patch_generation(
    incident_id: uuid.UUID,
    patch_id: uuid.UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PatchGenerationResponse:
    patch = await PatchProposalRepository(session).get_by_id(patch_id)
    if patch is None or patch.incident_id != incident_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Patch proposal not found",
        )
    request_id, correlation_id = _request_ids(request)
    return _response(patch, request_id, correlation_id)


@router.post(
    "/{incident_id}/patches/{patch_id}/approval",
    response_model=PatchGenerationResponse,
    dependencies=[Depends(require_recovery_orchestrator)],
)
async def decide_patch_approval(
    incident_id: uuid.UUID,
    patch_id: uuid.UUID,
    body: PatchApprovalRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PatchGenerationResponse:
    """Apply an explicit, authenticated operator decision to a pending patch."""
    patch = await PatchProposalRepository(session).get_by_id(patch_id)
    if patch is None or patch.incident_id != incident_id:
        raise HTTPException(status_code=404, detail="Patch proposal not found")
    if body.decision == ApprovalDecision.APPROVE and patch.status != PatchStatus.VALIDATED:
        raise HTTPException(
            status_code=409,
            detail="Patch must pass validation before it can be approved",
        )
    if body.decision == ApprovalDecision.REJECT and patch.status not in (
        PatchStatus.AWAITING_APPROVAL,
        PatchStatus.PROPOSED,
        PatchStatus.VALIDATED,
    ):
        raise HTTPException(
            status_code=409,
            detail="Patch is not awaiting an approval decision",
        )

    patch.status = (
        PatchStatus.APPROVED
        if body.decision == ApprovalDecision.APPROVE
        else PatchStatus.REJECTED
    )
    patch.updated_at = datetime.now(timezone.utc)
    request_id, correlation_id = _request_ids(request)
    return _response(patch, request_id, correlation_id)
