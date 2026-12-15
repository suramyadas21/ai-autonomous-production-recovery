"""Operator-facing workflow routes delegated to the Recovery Orchestrator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from core_api.auth import AuthenticatedUser, UserRole, require_role
from core_api.clients.recovery_orchestrator import (
    RecoveryOrchestratorClient,
    RecoveryOrchestratorUnavailable,
)
from core_api.db.repositories.incident_repository import (
    IncidentEvidenceRepository,
    IncidentRepository,
)
from core_api.dependencies import get_db
from shared.contracts.errors import ErrorResponse
from shared.config import get_settings
from shared.models.incident import ApprovalDecision

router = APIRouter(tags=["workflows"])

_SAMPLE_SOURCE_REVISION = "demo-baseline-v1"
_SAMPLE_SOURCE_CONTEXT_REFERENCE = "demo-snapshot-v1"
_SAMPLE_SOURCE_PATH = "src/lib/dashboard-data.mjs"
_SAMPLE_APPLICATION_NAME = "dashboard-react-app"
_SAMPLE_EVIDENCE = {
    "component": "Dashboard",
    "trigger": "null API response on initial render",
    "affected_version": "1.0.0",
}
_PROJECT_ROOT = Path(__file__).resolve().parents[5]
_SAMPLE_APP_ROOT = _PROJECT_ROOT / "demo" / "sample-react-app"


class InvestigationStartRequest(BaseModel):
    """Optional revision context accepted by the existing Orchestrator API."""

    source_revision: str | None = Field(default=None, max_length=255)


class PatchGenerationStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    investigation_id: UUID


class PatchDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: ApprovalDecision


def _error(status_code: int, code: str, message: str, request_id: str, correlation_id: str):
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {"code": code, "message": message},
            "request_id": request_id,
            "correlation_id": correlation_id,
        },
    )


def _orchestrator_client() -> RecoveryOrchestratorClient | None:
    settings = get_settings()
    if not settings.recovery_orchestrator_dispatch_key:
        return None
    return RecoveryOrchestratorClient(
        base_url=settings.recovery_orchestrator_url,
        dispatch_key=settings.recovery_orchestrator_dispatch_key,
    )


def _trusted_sample_source_context() -> dict[str, str] | None:
    """Read one fixed sample file; no caller-controlled path is accepted."""
    try:
        root = _SAMPLE_APP_ROOT.resolve(strict=True)
        if root != _SAMPLE_APP_ROOT:
            return None
        source_candidate = root / _SAMPLE_SOURCE_PATH
        if source_candidate.is_symlink():
            return None
        source = source_candidate.resolve(strict=True)
        source.relative_to(root)
        if not source.is_file() or source.stat().st_size > 65_536:
            return None
        return {"path": _SAMPLE_SOURCE_PATH, "content": source.read_text(encoding="utf-8")}
    except (OSError, RuntimeError, UnicodeError, ValueError):
        return None


async def _is_trusted_sample_incident(
    incident_id: UUID,
    session: AsyncSession,
) -> bool:
    incident = await IncidentRepository(session).get_by_id(incident_id)
    if (
        incident is None
        or incident.application_name != _SAMPLE_APPLICATION_NAME
        or incident.environment.lower() != "staging"
        or incident.error_type != "rendering_failure"
        or incident.source != "frontend"
        or incident.error_message
        != "React Dashboard component renders blank page when API data is null"
    ):
        return False
    evidence = await IncidentEvidenceRepository(session).list_by_incident(incident_id)
    return any(item.evidence_metadata == _SAMPLE_EVIDENCE for item in evidence)


async def _forward_response(
    response,
    request: Request,
    *,
    expected_ids: dict[str, str],
    expected_patch_status: str | None = None,
) -> JSONResponse:
    request_id = request.state.request_id
    correlation_id = request.state.correlation_id
    try:
        payload = response.json()
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        payload = None
    if response.is_success:
        if (
            not isinstance(payload, dict)
            or payload.get("request_id") != request_id
            or payload.get("correlation_id") != correlation_id
            or any(str(payload.get(field)) != expected for field, expected in expected_ids.items())
            or (expected_patch_status is not None and payload.get("status") != expected_patch_status)
        ):
            return _error(
                status.HTTP_502_BAD_GATEWAY,
                "WORKFLOW_RESPONSE_INVALID",
                "Recovery Orchestrator returned an invalid response",
                request_id,
                correlation_id,
            )
        return JSONResponse(status_code=response.status_code, content=payload)

    try:
        error = ErrorResponse.model_validate(payload)
    except (ValidationError, TypeError):
        return _error(
            status.HTTP_502_BAD_GATEWAY,
            "WORKFLOW_RESPONSE_INVALID",
            "Recovery Orchestrator returned an invalid error response",
            request_id,
            correlation_id,
        )
    if response.status_code not in {404, 409, 422, 503}:
        return _error(
            status.HTTP_502_BAD_GATEWAY,
            "WORKFLOW_FAILED",
            "Recovery workflow request failed",
            request_id,
            correlation_id,
        )
    return _error(
        response.status_code,
        error.error.code,
        error.error.message,
        request_id,
        correlation_id,
    )


@router.post(
    "/api/v1/incidents/{incident_id}/investigations",
    summary="Start an investigation",
    description="Starts an investigation through the authenticated Recovery Orchestrator.",
    dependencies=[Depends(require_role(UserRole.OPERATOR, UserRole.ADMINISTRATOR))],
)
async def start_investigation(
    incident_id: UUID,
    body: InvestigationStartRequest,
    request: Request,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
):
    settings = get_settings()
    request_id = request.state.request_id
    correlation_id = request.state.correlation_id

    if not settings.recovery_orchestrator_dispatch_key:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WORKFLOW_DISPATCH_UNAVAILABLE",
            "Workflow dispatch is not configured",
            request_id,
            correlation_id,
        )

    client = _orchestrator_client()
    if client is None:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WORKFLOW_DISPATCH_UNAVAILABLE",
            "Workflow dispatch is not configured",
            request_id,
            correlation_id,
        )
    try:
        response = await client.start_investigation(
            str(incident_id),
            source_revision=body.source_revision,
            request_id=request_id,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
        )
    except RecoveryOrchestratorUnavailable:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WORKFLOW_DISPATCH_UNAVAILABLE",
            "Recovery Orchestrator is unavailable",
            request_id,
            correlation_id,
        )

    try:
        payload = response.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        payload = None

    if response.is_success:
        if (
            not isinstance(payload, dict)
            or payload.get("request_id") != request_id
            or payload.get("correlation_id") != correlation_id
        ):
            return _error(
                status.HTTP_502_BAD_GATEWAY,
                "WORKFLOW_RESPONSE_INVALID",
                "Recovery Orchestrator returned an invalid response",
                request_id,
                correlation_id,
            )
        return JSONResponse(status_code=response.status_code, content=payload)

    allowed_error_statuses = {404, 409, 422, 500, 502, 503}
    if response.status_code not in allowed_error_statuses:
        return _error(
            status.HTTP_502_BAD_GATEWAY,
            "WORKFLOW_RESPONSE_INVALID",
            "Recovery Orchestrator returned an invalid error response",
            request_id,
            correlation_id,
        )
    try:
        from shared.contracts.errors import ErrorResponse

        downstream_error = ErrorResponse.model_validate(payload)
    except (ValidationError, TypeError):
        return _error(
            status.HTTP_502_BAD_GATEWAY,
            "WORKFLOW_RESPONSE_INVALID",
            "Recovery Orchestrator returned an invalid error response",
            request_id,
            correlation_id,
        )
    if response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR:
        return _error(
            status.HTTP_502_BAD_GATEWAY,
            "WORKFLOW_FAILED",
            "Investigation workflow failed",
            request_id,
            correlation_id,
        )
    return _error(
        response.status_code,
        downstream_error.error.code,
        downstream_error.error.message,
        request_id,
        correlation_id,
    )


@router.post(
    "/api/v1/incidents/{incident_id}/patches",
    summary="Generate a patch for the trusted React dashboard sample",
    dependencies=[Depends(require_role(UserRole.OPERATOR, UserRole.ADMINISTRATOR))],
)
async def generate_sample_patch(
    incident_id: UUID,
    body: PatchGenerationStartRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
):
    request_id = request.state.request_id
    correlation_id = request.state.correlation_id
    if not await _is_trusted_sample_incident(incident_id, session):
        return _error(
            status.HTTP_404_NOT_FOUND,
            "SAMPLE_INCIDENT_NOT_FOUND",
            "Trusted React dashboard sample incident not found",
            request_id,
            correlation_id,
        )
    source_context = _trusted_sample_source_context()
    if source_context is None:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "SAMPLE_SOURCE_UNAVAILABLE",
            "Trusted sample source is unavailable",
            request_id,
            correlation_id,
        )
    client = _orchestrator_client()
    if client is None:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WORKFLOW_DISPATCH_UNAVAILABLE",
            "Workflow dispatch is not configured",
            request_id,
            correlation_id,
        )
    try:
        response = await client.request_patch_generation(
            str(incident_id),
            {
                "investigation_id": str(body.investigation_id),
                "source_revision": _SAMPLE_SOURCE_REVISION,
                "source_context_reference": _SAMPLE_SOURCE_CONTEXT_REFERENCE,
                "source_context": [source_context],
            },
            request_id=request_id,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
        )
    except RecoveryOrchestratorUnavailable:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WORKFLOW_DISPATCH_UNAVAILABLE",
            "Recovery Orchestrator is unavailable",
            request_id,
            correlation_id,
        )
    return await _forward_response(
        response,
        request,
        expected_ids={"incident_id": str(incident_id), "investigation_id": str(body.investigation_id)},
    )


@router.get(
    "/api/v1/incidents/{incident_id}/patches/{patch_id}",
    summary="Retrieve a generated patch for review",
    dependencies=[Depends(require_role(UserRole.OPERATOR, UserRole.ADMINISTRATOR))],
)
async def get_patch(
    incident_id: UUID,
    patch_id: UUID,
    request: Request,
):
    request_id = request.state.request_id
    correlation_id = request.state.correlation_id
    client = _orchestrator_client()
    if client is None:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WORKFLOW_DISPATCH_UNAVAILABLE",
            "Workflow dispatch is not configured",
            request_id,
            correlation_id,
        )
    try:
        response = await client.get_patch(
            str(incident_id), str(patch_id),
            request_id=request_id, correlation_id=correlation_id,
        )
    except RecoveryOrchestratorUnavailable:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WORKFLOW_DISPATCH_UNAVAILABLE",
            "Recovery Orchestrator is unavailable",
            request_id,
            correlation_id,
        )
    return await _forward_response(
        response,
        request,
        expected_ids={"incident_id": str(incident_id), "patch_id": str(patch_id)},
    )


@router.post(
    "/api/v1/incidents/{incident_id}/patches/{patch_id}/validations",
    summary="Validate a generated patch",
    dependencies=[Depends(require_role(UserRole.OPERATOR, UserRole.ADMINISTRATOR))],
)
async def validate_patch(
    incident_id: UUID,
    patch_id: UUID,
    request: Request,
):
    request_id = request.state.request_id
    correlation_id = request.state.correlation_id
    client = _orchestrator_client()
    if client is None:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WORKFLOW_DISPATCH_UNAVAILABLE",
            "Workflow dispatch is not configured",
            request_id,
            correlation_id,
        )
    try:
        response = await client.validate_patch(
            str(incident_id), str(patch_id),
            request_id=request_id, correlation_id=correlation_id,
        )
    except RecoveryOrchestratorUnavailable:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WORKFLOW_DISPATCH_UNAVAILABLE",
            "Recovery Orchestrator is unavailable",
            request_id,
            correlation_id,
        )
    return await _forward_response(
        response,
        request,
        expected_ids={"patch_id": str(patch_id)},
    )


@router.post(
    "/api/v1/incidents/{incident_id}/patches/{patch_id}/approval",
    summary="Record an explicit operator patch decision",
)
async def decide_patch(
    incident_id: UUID,
    patch_id: UUID,
    body: PatchDecisionRequest,
    request: Request,
    user: AuthenticatedUser = Depends(
        require_role(UserRole.OPERATOR, UserRole.ADMINISTRATOR)
    ),
):
    request_id = request.state.request_id
    correlation_id = request.state.correlation_id
    client = _orchestrator_client()
    if client is None:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WORKFLOW_DISPATCH_UNAVAILABLE",
            "Workflow dispatch is not configured",
            request_id,
            correlation_id,
        )
    try:
        response = await client.decide_patch_approval(
            str(incident_id),
            str(patch_id),
            decision=body.decision.value,
            operator_id=user.subject,
            request_id=request_id,
            correlation_id=correlation_id,
        )
    except RecoveryOrchestratorUnavailable:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WORKFLOW_DISPATCH_UNAVAILABLE",
            "Recovery Orchestrator is unavailable",
            request_id,
            correlation_id,
        )
    expected_status = "APPROVED" if body.decision == ApprovalDecision.APPROVE else "REJECTED"
    return await _forward_response(
        response,
        request,
        expected_ids={"incident_id": str(incident_id), "patch_id": str(patch_id)},
        expected_patch_status=expected_status,
    )
