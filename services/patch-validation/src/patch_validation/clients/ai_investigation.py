"""Authenticated read client for AI Investigation-owned investigation records."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError


def _record_ai_record_auth_diagnostic(
    service_key: str, base_url: str, outcome: str = "request_ready"
) -> None:
    fingerprint = hashlib.sha256(service_key.encode("utf-8")).hexdigest()[:12] if service_key else "NOT CONFIGURED"
    message = (
        "Patch Validation-to-AI Investigation auth: "
        f"configured={bool(service_key)} sha256_12={fingerprint} "
        f"authorization_header_present={bool(service_key)} authorization_scheme="
        f"{'Bearer' if service_key else 'NONE'} base_url={base_url} outcome={outcome}"
    )
    print(message)
    try:
        directory = Path.cwd() / "demo" / "run-reports"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"auth-fingerprint-patch-ai-{uuid.uuid4().hex}.log").write_text(
            message + "\n", encoding="utf-8", newline="\n"
        )
    except OSError:
        pass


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
        _record_ai_record_auth_diagnostic(service_key, self._base_url)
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
            _record_ai_record_auth_diagnostic(
                self._service_key,
                self._base_url,
                f"transport_error_type={type(exc).__name__}",
            )
            raise AIInvestigationRecordClientError(
                "AI Investigation record service unavailable"
            ) from exc
        if response.status_code == 404:
            raise AIInvestigationRecordNotFoundError("Investigation not found")
        if response.status_code != 200:
            _record_ai_record_auth_diagnostic(
                self._service_key,
                self._base_url,
                f"response_status={response.status_code}",
            )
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
