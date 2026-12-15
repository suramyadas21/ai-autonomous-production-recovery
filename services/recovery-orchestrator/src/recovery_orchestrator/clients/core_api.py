"""Authenticated Core API client for incident and evidence retrieval."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any
from pathlib import Path

import httpx
from pydantic import BaseModel, ValidationError


def _record_core_api_auth_diagnostic(
    service_credential: str, api_key: str, base_url: str, outcome: str = "request_ready"
) -> None:
    """Record safe metadata for the Orchestrator-to-Core API request."""
    fingerprint = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12] if api_key else "NOT CONFIGURED"
    role = service_credential.partition(":")[2].lower()
    credential_fingerprint = hashlib.sha256(service_credential.encode("utf-8")).hexdigest()[:12] if service_credential else "NOT CONFIGURED"
    authorization = f"Bearer {api_key}" if api_key else ""
    message = (
        "Orchestrator-to-Core API auth: "
        f"service_credential_configured={bool(service_credential)} "
        f"service_credential_sha256_12={credential_fingerprint} role_valid={role in {'administrator', 'approver', 'operator', 'auditor'} } "
        f"authorization_key_sha256_12={fingerprint} "
        f"authorization_header_present={bool(authorization)} authorization_scheme="
        f"{'Bearer' if authorization else 'NONE'} base_url={base_url} outcome={outcome}"
    )
    print(message)
    try:
        directory = Path.cwd() / "demo" / "run-reports"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"auth-fingerprint-orchestrator-core-api-{uuid.uuid4().hex}.log").write_text(
            message + "\n", encoding="utf-8", newline="\n"
        )
    except OSError:
        pass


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
        self._service_credential = service_credential
        self._api_key = service_credential.split(":", 1)[0]
        _record_core_api_auth_diagnostic(service_credential, self._api_key, self._base_url)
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
            _record_core_api_auth_diagnostic(
                self._service_credential,
                self._api_key,
                self._base_url,
                f"transport_error_type={type(exc).__name__}",
            )
            raise CoreAPIClientError("Core API incident source unavailable") from exc

        if response.status_code == 404:
            raise CoreAPIIncidentNotFoundError("Incident not found")
        if response.status_code != 200:
            _record_core_api_auth_diagnostic(
                self._service_credential,
                self._api_key,
                self._base_url,
                f"response_status={response.status_code}",
            )
            raise CoreAPIClientError("Core API incident source request failed")

        try:
            return CoreAPIIncident.model_validate(response.json())
        except (ValueError, ValidationError, TypeError) as exc:
            _record_core_api_auth_diagnostic(
                self._service_credential,
                self._api_key,
                self._base_url,
                f"response_validation_error_type={type(exc).__name__}",
            )
            raise CoreAPIClientError("Core API returned an invalid incident response") from exc
