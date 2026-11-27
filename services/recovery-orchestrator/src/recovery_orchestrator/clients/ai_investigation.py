"""Authenticated client for the AI Investigation Service contract."""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel, ValidationError


class AIInvestigationClientError(Exception):
    """Safe error returned by or encountered calling AI Investigation."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.safe_message = message


class InvestigationEvidence(BaseModel):
    evidence_type: str
    evidence_reference: str
    evidence_metadata: dict[str, Any] | None = None


class InvestigationRequestBody(BaseModel):
    application_name: str
    environment: str
    error_type: str
    error_message: str
    source: str
    evidence: list[InvestigationEvidence]
    source_revision: str | None = None


class InvestigationResult(BaseModel):
    investigation_id: str
    incident_id: str
    source_revision: str | None = None
    probable_root_cause: str
    confidence: float | None
    findings: list[str]
    recommended_actions: list[str]
    relevant_files: list[str]
    potential_risks: list[str]
    missing_information: list[str]
    requires_human_review: bool
    provider_name: str
    model_name: str
    prompt_version: str | None
    request_id: str
    correlation_id: str


_SAFE_STATUS_MESSAGES = {
    401: "AI Investigation authentication failed",
    403: "AI Investigation authorization failed",
    409: "Investigation request conflicts with an existing idempotency key",
    422: "AI Investigation request was invalid",
    502: "AI provider response was invalid",
    503: "AI provider unavailable",
}


class AIInvestigationClient:
    def __init__(
        self,
        *,
        base_url: str,
        service_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 45.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        if not service_key:
            raise ValueError("AI Investigation Orchestrator key is required")
        self._service_key = service_key
        self._transport = transport
        self._timeout = timeout

    async def get_investigation(
        self,
        incident_id: str,
        investigation_id: str,
        *,
        request_id: str,
        correlation_id: str,
    ) -> InvestigationResult:
        """Read a complete persisted finding set through the AI service API."""
        headers = {
            "Authorization": f"Bearer {self._service_key}",
            "X-Request-ID": request_id,
            "X-Correlation-ID": correlation_id,
        }
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                response = await client.get(
                    f"{self._base_url}/api/v1/incidents/{incident_id}/investigations/{investigation_id}",
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise AIInvestigationClientError(
                503, "AI Investigation Service unavailable"
            ) from exc
        if response.status_code == 404:
            raise AIInvestigationClientError(404, "Investigation not found")
        if response.status_code != 200:
            message = (
                "Complete investigation findings are unavailable"
                if response.status_code == 409
                else "AI Investigation Service request failed"
            )
            raise AIInvestigationClientError(response.status_code, message)
        try:
            return InvestigationResult.model_validate(response.json())
        except (ValueError, ValidationError, TypeError) as exc:
            raise AIInvestigationClientError(
                502, "AI Investigation returned an invalid response"
            ) from exc

    async def investigate(
        self,
        incident_id: str,
        body: InvestigationRequestBody,
        *,
        request_id: str,
        correlation_id: str,
        idempotency_key: str,
    ) -> InvestigationResult:
        if not idempotency_key:
            raise ValueError("An idempotency key is required for investigation dispatch")
        headers = {
            "Authorization": f"Bearer {self._service_key}",
            "X-Request-ID": request_id,
            "X-Correlation-ID": correlation_id,
            "Idempotency-Key": idempotency_key,
        }
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=self._timeout,
            ) as client:
                response = await client.post(
                    f"{self._base_url}/api/v1/incidents/{incident_id}/investigations",
                    headers=headers,
                    json=body.model_dump(mode="json"),
                )
        except httpx.HTTPError as exc:
            raise AIInvestigationClientError(
                503, "AI Investigation Service unavailable"
            ) from exc

        if response.status_code != 200:
            message = _SAFE_STATUS_MESSAGES.get(
                response.status_code, "AI Investigation Service request failed"
            )
            raise AIInvestigationClientError(response.status_code, message)

        try:
            return InvestigationResult.model_validate(response.json())
        except (ValueError, ValidationError, TypeError) as exc:
            raise AIInvestigationClientError(
                502, "AI Investigation returned an invalid response"
            ) from exc
