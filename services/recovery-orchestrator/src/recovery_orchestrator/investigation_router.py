"""Authenticated runtime entry point for one investigation workflow step."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from recovery_orchestrator.auth import require_workflow_caller
from recovery_orchestrator.clients.ai_investigation import InvestigationResult
from recovery_orchestrator.investigation_dispatch import (
    InvestigationDispatchError,
    dispatch_investigation,
)
from shared.contracts.errors import ErrorDetail, ErrorResponse

router = APIRouter(tags=["investigation"])


class InvestigationWorkflowRequest(BaseModel):
    """Caller context needed to dispatch one investigation attempt."""

    source_revision: str | None = Field(default=None, max_length=255)


_ERROR_CODES = {
    404: "INCIDENT_NOT_FOUND",
    409: "INVESTIGATION_CONFLICT",
    422: "INVESTIGATION_REQUEST_INVALID",
    502: "INVESTIGATION_RESPONSE_INVALID",
    503: "INVESTIGATION_DEPENDENCY_UNAVAILABLE",
}


@router.post(
    "/api/v1/incidents/{incident_id}/investigations",
    response_model=InvestigationResult,
    dependencies=[Depends(require_workflow_caller)],
)
async def start_investigation_workflow(
    incident_id: UUID,
    body: InvestigationWorkflowRequest,
    request: Request,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
) -> InvestigationResult | JSONResponse:
    """Retrieve incident evidence and dispatch one caller-identified attempt."""

    request_id = request.state.request_id
    correlation_id = request.state.correlation_id
    try:
        return await dispatch_investigation(
            str(incident_id),
            source_revision=body.source_revision,
            request_id=request_id,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
        )
    except InvestigationDispatchError as exc:
        error = ErrorResponse(
            error=ErrorDetail(
                code=_ERROR_CODES.get(exc.status_code, "INVESTIGATION_FAILED"),
                message=exc.safe_message,
            ),
            request_id=request_id,
            correlation_id=correlation_id,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=error.model_dump(mode="json"),
        )
