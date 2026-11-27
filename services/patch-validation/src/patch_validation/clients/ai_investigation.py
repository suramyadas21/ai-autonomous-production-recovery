"""Authenticated read client for AI Investigation-owned investigation records."""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel, ValidationError


class AIInvestigationRecordClientError(Exception):
    """Safe communication or response error."""


class AIInvestigationRecordNotFoundError(AIInvestigationRecordClientError):
    """Investigation is absent or does not belong to the requested incident."""


class AIInvestigationRecord(BaseModel):
    investigation_id: str
    incident_id: str
    source_revision: str | None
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


class AIInvestigationRecordClient:
    def __init__(
        self,
        *,
        base_url: str,
        service_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        if not service_key:
            raise ValueError("AI Investigation service key is required")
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
    ) -> AIInvestigationRecord:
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
            raise AIInvestigationRecordClientError(
                "AI Investigation record service unavailable"
            ) from exc
        if response.status_code == 404:
            raise AIInvestigationRecordNotFoundError("Investigation not found")
        if response.status_code != 200:
            raise AIInvestigationRecordClientError(
                "AI Investigation record request failed"
            )
        try:
            payload: Any = response.json()
            return AIInvestigationRecord.model_validate(payload)
        except (ValueError, TypeError, ValidationError) as exc:
            raise AIInvestigationRecordClientError(
                "AI Investigation returned an invalid record"
            ) from exc
