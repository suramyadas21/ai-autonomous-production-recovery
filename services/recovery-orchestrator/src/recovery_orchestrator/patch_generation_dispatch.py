"""One Orchestrator-owned patch proposal dispatch step; no workflow retries."""

from __future__ import annotations

from uuid import UUID

from recovery_orchestrator.clients.ai_investigation import (
    AIInvestigationClient,
    AIInvestigationClientError,
)
from recovery_orchestrator.clients.patch_validation import (
    PatchGenerationRequestBody,
    PatchGenerationResult,
    PatchInvestigationFindings,
    PatchSourceContextFile,
    PatchValidationClient,
    PatchValidationClientError,
)
from shared.config import AppSettings, get_settings


class PatchGenerationDispatchError(Exception):
    """Safe failure crossing the Orchestrator workflow API boundary."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.safe_message = message


async def dispatch_patch_generation(
    incident_id: str,
    *,
    investigation_id: UUID,
    source_revision: str,
    source_context_reference: str,
    source_context: list[PatchSourceContextFile],
    request_id: str,
    correlation_id: str,
    idempotency_key: str,
    ai_investigation_client: AIInvestigationClient | None = None,
    patch_validation_client: PatchValidationClient | None = None,
    settings: AppSettings | None = None,
) -> PatchGenerationResult:
    """Read persisted findings, then request one proposal from Patch service."""
    effective_settings = settings or get_settings()
    ai_client = ai_investigation_client or AIInvestigationClient(
        base_url=effective_settings.ai_investigation_url,
        service_key=effective_settings.ai_investigation_recovery_orchestrator_key,
    )
    try:
        investigation = await ai_client.get_investigation(
            incident_id,
            str(investigation_id),
            request_id=request_id,
            correlation_id=correlation_id,
        )
    except AIInvestigationClientError as exc:
        code = "INVESTIGATION_NOT_FOUND" if exc.status_code == 404 else (
            "INVESTIGATION_SOURCE_UNAVAILABLE"
            if exc.status_code >= 500
            else "INVESTIGATION_UNAVAILABLE"
        )
        message = "Investigation not found" if exc.status_code == 404 else (
            "Investigation service unavailable"
            if exc.status_code >= 500
            else "Investigation could not be retrieved"
        )
        raise PatchGenerationDispatchError(exc.status_code, code, message) from exc

    if investigation.incident_id != incident_id or investigation.investigation_id != str(
        investigation_id
    ):
        raise PatchGenerationDispatchError(
            502, "INVESTIGATION_RESPONSE_INVALID", "Investigation response was invalid"
        )
    request_body = PatchGenerationRequestBody(
        investigation_id=investigation_id,
        source_revision=source_revision,
        source_context_reference=source_context_reference,
        investigation_findings=PatchInvestigationFindings(
            probable_root_cause=investigation.probable_root_cause,
            findings=investigation.findings,
            recommended_actions=investigation.recommended_actions,
            relevant_files=investigation.relevant_files,
            confidence=investigation.confidence,
            potential_risks=investigation.potential_risks,
            missing_information=investigation.missing_information,
        ),
        source_context=source_context,
    )
    patch_client = patch_validation_client or PatchValidationClient(
        base_url=effective_settings.patch_validation_url,
        service_key=effective_settings.patch_validation_recovery_orchestrator_key,
    )
    try:
        return await patch_client.generate_patch(
            incident_id,
            request_body,
            request_id=request_id,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
        )
    except PatchValidationClientError as exc:
        raise PatchGenerationDispatchError(
            exc.status_code, exc.code, exc.safe_message
        ) from exc
