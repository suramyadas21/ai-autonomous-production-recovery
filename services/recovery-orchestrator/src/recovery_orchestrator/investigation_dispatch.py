"""Narrow Recovery Orchestrator capability to retrieve and dispatch investigations."""

from __future__ import annotations

from recovery_orchestrator.clients.ai_investigation import (
    AIInvestigationClient,
    AIInvestigationClientError,
    InvestigationRequestBody,
    InvestigationResult,
)
from recovery_orchestrator.clients.core_api import (
    CoreAPIClient,
    CoreAPIClientError,
    CoreAPIIncidentNotFoundError,
)
from shared.config import AppSettings, get_settings


class InvestigationDispatchError(Exception):
    """Safe service-boundary error for the calling workflow component."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.safe_message = message


async def dispatch_investigation(
    incident_id: str,
    *,
    source_revision: str | None,
    request_id: str,
    correlation_id: str,
    idempotency_key: str,
    core_api_client: CoreAPIClient | None = None,
    ai_investigation_client: AIInvestigationClient | None = None,
    settings: AppSettings | None = None,
) -> InvestigationResult:
    """Fetch Core API evidence and forward one caller-identified attempt.

    Retry decisions and generation of a new idempotency key for a new logical
    attempt remain responsibilities of the calling Recovery Orchestrator
    workflow; this function performs no retries.
    """

    effective_settings = settings or get_settings()
    core_client = core_api_client or CoreAPIClient(
        base_url=effective_settings.core_api_url,
        service_credential=effective_settings.core_api_recovery_orchestrator_credential,
    )
    ai_client = ai_investigation_client or AIInvestigationClient(
        base_url=effective_settings.ai_investigation_url,
        service_key=effective_settings.ai_investigation_recovery_orchestrator_key,
    )

    try:
        incident = await core_client.get_incident(
            incident_id,
            request_id=request_id,
            correlation_id=correlation_id,
        )
    except CoreAPIIncidentNotFoundError as exc:
        raise InvestigationDispatchError(404, "Incident not found") from exc
    except CoreAPIClientError as exc:
        raise InvestigationDispatchError(503, "Incident source unavailable") from exc

    if incident.incident_id != incident_id:
        raise InvestigationDispatchError(502, "Core API returned a mismatched incident")

    request_body = InvestigationRequestBody(
        application_name=incident.application_name,
        environment=incident.environment,
        error_type=incident.error_type,
        error_message=incident.error_message,
        source=incident.source,
        evidence=[
            {
                "evidence_type": item.evidence_type,
                "evidence_reference": item.evidence_reference,
                "evidence_metadata": item.evidence_metadata,
            }
            for item in incident.evidence
        ],
        source_revision=source_revision,
    )

    try:
        return await ai_client.investigate(
            incident_id,
            request_body,
            request_id=request_id,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
        )
    except AIInvestigationClientError as exc:
        raise InvestigationDispatchError(exc.status_code, exc.safe_message) from exc
