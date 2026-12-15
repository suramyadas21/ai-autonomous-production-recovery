"""Authenticated runtime entry point for one patch-proposal workflow step."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

from recovery_orchestrator.auth import require_workflow_caller
from recovery_orchestrator.clients.patch_validation import (
    PatchGenerationResult,
    PatchSourceContextFile,
    PatchValidationClient,
    PatchValidationClientError,
    PatchValidationResult,
)
from recovery_orchestrator.patch_generation_dispatch import (
    PatchGenerationDispatchError,
    dispatch_patch_generation,
)
from shared.config import get_settings
from shared.contracts.errors import ErrorDetail, ErrorResponse

router = APIRouter(tags=["patch-generation"])


def _patch_client() -> PatchValidationClient:
    settings = get_settings()
    if not settings.patch_validation_recovery_orchestrator_key:
        raise PatchValidationClientError(
            503, "PATCH_VALIDATION_UNAVAILABLE", "Patch service is not configured"
        )
    return PatchValidationClient(
        base_url=settings.patch_validation_url,
        service_key=settings.patch_validation_recovery_orchestrator_key,
    )


def _patch_error(request: Request, exc: PatchValidationClientError) -> JSONResponse:
    status_code = exc.status_code if exc.status_code in {404, 409, 422, 503} else 502
    error = ErrorResponse(
        error=ErrorDetail(code=exc.code, message=exc.safe_message),
        request_id=request.state.request_id,
        correlation_id=request.state.correlation_id,
    )
    return JSONResponse(status_code=status_code, content=error.model_dump(mode="json"))


class PatchWorkflowRequest(BaseModel):
    """Caller supplies source context; findings come from AI Investigation."""

    model_config = ConfigDict(extra="forbid")

    investigation_id: UUID
    source_revision: str = Field(min_length=1, max_length=255)
    source_context_reference: str = Field(min_length=1, max_length=500)
    source_context: list[PatchSourceContextFile] = Field(min_length=1)


class PatchApprovalWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: str = Field(pattern="^(APPROVE|REJECT)$")
    operator_id: str = Field(min_length=1, max_length=255)


@router.post(
    "/api/v1/incidents/{incident_id}/patches",
    response_model=PatchGenerationResult,
    status_code=201,
    dependencies=[Depends(require_workflow_caller)],
)
async def start_patch_generation_workflow(
    incident_id: UUID,
    body: PatchWorkflowRequest,
    request: Request,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
) -> PatchGenerationResult | JSONResponse:
    """Retrieve findings and dispatch one proposal request without retries."""
    request_id = request.state.request_id
    correlation_id = request.state.correlation_id
    try:
        return await dispatch_patch_generation(
            str(incident_id),
            investigation_id=body.investigation_id,
            source_revision=body.source_revision,
            source_context_reference=body.source_context_reference,
            source_context=body.source_context,
            request_id=request_id,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
        )
    except PatchGenerationDispatchError as exc:
        error = ErrorResponse(
            error=ErrorDetail(code=exc.code, message=exc.safe_message),
            request_id=request_id,
            correlation_id=correlation_id,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=error.model_dump(mode="json"),
        )


@router.get(
    "/api/v1/incidents/{incident_id}/patches/{patch_id}",
    response_model=PatchGenerationResult,
    dependencies=[Depends(require_workflow_caller)],
)
async def get_patch_proposal(
    incident_id: UUID,
    patch_id: UUID,
    request: Request,
) -> PatchGenerationResult | JSONResponse:
    try:
        return await _patch_client().get_patch(
            str(incident_id),
            str(patch_id),
            request_id=request.state.request_id,
            correlation_id=request.state.correlation_id,
        )
    except PatchValidationClientError as exc:
        return _patch_error(request, exc)


@router.post(
    "/api/v1/incidents/{incident_id}/patches/{patch_id}/validations",
    response_model=PatchValidationResult,
    dependencies=[Depends(require_workflow_caller)],
)
async def validate_patch_proposal(
    incident_id: UUID,
    patch_id: UUID,
    request: Request,
) -> PatchValidationResult | JSONResponse:
    try:
        return await _patch_client().validate_patch(
            str(incident_id),
            str(patch_id),
            request_id=request.state.request_id,
            correlation_id=request.state.correlation_id,
        )
    except PatchValidationClientError as exc:
        return _patch_error(request, exc)


@router.post(
    "/api/v1/incidents/{incident_id}/patches/{patch_id}/approval",
    dependencies=[Depends(require_workflow_caller)],
)
async def decide_patch_proposal(
    incident_id: UUID,
    patch_id: UUID,
    body: PatchApprovalWorkflowRequest,
    request: Request,
):
    """Forward one explicit decision to the Patch and Validation service."""
    try:
        result = await _patch_client().decide_patch_approval(
            str(incident_id),
            str(patch_id),
            decision=body.decision,
            operator_id=body.operator_id,
            request_id=request.state.request_id,
            correlation_id=request.state.correlation_id,
        )
        return result
    except PatchValidationClientError as exc:
        return _patch_error(request, exc)
