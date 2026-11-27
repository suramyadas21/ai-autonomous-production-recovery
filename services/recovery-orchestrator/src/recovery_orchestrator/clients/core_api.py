"""Authenticated Core API client for incident and evidence retrieval."""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel, ValidationError


class CoreAPIClientError(Exception):
    """Safe Core API communication or response error."""


class CoreAPIIncidentNotFoundError(CoreAPIClientError):
    """The requested incident does not exist in Core API."""


class CoreAPIEvidence(BaseModel):
    evidence_type: str
    evidence_reference: str
    evidence_metadata: dict[str, Any] | None = None


class CoreAPIIncident(BaseModel):
    """Minimal validated Core API response needed for investigation dispatch."""

    incident_id: str
    application_name: str
    environment: str
    error_type: str
    error_message: str
    source: str
    correlation_id: str | None = None
    evidence: list[CoreAPIEvidence]


class CoreAPIClient:
    def __init__(
        self,
        *,
        base_url: str,
        service_credential: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        if not service_credential or ":" not in service_credential:
            raise ValueError("Core API Orchestrator credential must include a role")
        self._api_key = service_credential.split(":", 1)[0]
        self._transport = transport
        self._timeout = timeout

    async def get_incident(
        self,
        incident_id: str,
        *,
        request_id: str,
        correlation_id: str,
    ) -> CoreAPIIncident:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "X-Request-ID": request_id,
            "X-Correlation-ID": correlation_id,
        }
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=self._timeout,
            ) as client:
                response = await client.get(
                    f"{self._base_url}/api/v1/incidents/{incident_id}",
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise CoreAPIClientError("Core API incident source unavailable") from exc

        if response.status_code == 404:
            raise CoreAPIIncidentNotFoundError("Incident not found")
        if response.status_code != 200:
            raise CoreAPIClientError("Core API incident source request failed")

        try:
            return CoreAPIIncident.model_validate(response.json())
        except (ValueError, ValidationError, TypeError) as exc:
            raise CoreAPIClientError("Core API returned an invalid incident response") from exc
