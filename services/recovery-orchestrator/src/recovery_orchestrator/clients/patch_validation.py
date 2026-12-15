"""Authenticated client for Patch and Validation Service proposals."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from uuid import UUID
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError


def _record_patch_auth_diagnostic(service_key: str, base_url: str, outcome: str = "request_ready") -> None:
    """Record safe metadata for Orchestrator-to-Patch Validation calls."""
    fingerprint = hashlib.sha256(service_key.encode("utf-8")).hexdigest()[:12] if service_key else "NOT CONFIGURED"
    message = (
        "Orchestrator-to-Patch Validation auth: "
        f"configured={bool(service_key)} sha256_12={fingerprint} "
        f"authorization_header_present={bool(service_key)} authorization_scheme="
        f"{'Bearer' if service_key else 'NONE'} base_url={base_url} outcome={outcome}"
    )
    print(message)
    try:
        directory = Path.cwd() / "demo" / "run-reports"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"auth-fingerprint-orchestrator-patch-{uuid.uuid4().hex}.log").write_text(
            message + "\n", encoding="utf-8", newline="\n"
        )
    except OSError:
        pass


class PatchValidationClientError(Exception):
    """Safe service communication or provider error."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.safe_message = message


class PatchInvestigationFindings(BaseModel):
    probable_root_cause: str
    findings: list[str]
    recommended_actions: list[str]
    relevant_files: list[str]
    confidence: float | None
    potential_risks: list[str]
    missing_information: list[str]


class PatchSourceContextFile(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str = Field(max_length=65536)


class PatchGenerationRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    investigation_id: UUID
    source_revision: str = Field(min_length=1, max_length=255)
    source_context_reference: str = Field(min_length=1, max_length=500)
    investigation_findings: PatchInvestigationFindings
    source_context: list[PatchSourceContextFile] = Field(min_length=1)


class PatchGenerationResult(BaseModel):
    patch_id: UUID
    incident_id: UUID
    investigation_id: UUID
    patch_version: int
    source_revision: str
    generation_status: str
    status: str
    description: str | None
    patch_diff: str | None
    risk_level: str | None
    provider_name: str | None
    model_name: str | None
    prompt_version: str | None
    request_id: str
    correlation_id: str


class PatchValidationResult(BaseModel):
    outcome: str
    validation_id: UUID | None = None
    validation_status: str | None = None
    patch_id: UUID
    patch_version: int | None = None
    source_revision: str | None = None
    failure_category: str | None = None
    test_results: dict[str, dict[str, Any]] | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    details: str | None = None
    request_id: str
    correlation_id: str


_SAFE_FAILURES = {
    "PATCH_SOURCE_REVISION_UNAVAILABLE": (
        409,
        "Persisted investigation has no source revision",
    ),
    "PATCH_SOURCE_REVISION_CONFLICT": (
        409,
        "Source revision does not match persisted investigation",
    ),
    "PATCH_PROVIDER_TIMEOUT": (503, "AI provider timed out"),
    "PATCH_PROVIDER_UNAVAILABLE": (503, "AI provider unavailable"),
    "PATCH_PROVIDER_RESPONSE_INVALID": (502, "AI provider returned an invalid patch proposal"),
    "PATCH_PERSISTENCE_FAILED": (503, "Patch proposal could not be recorded"),
}


class PatchValidationClient:
    def __init__(
        self,
        *,
        base_url: str,
        service_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 90.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        if not service_key:
            raise ValueError("Patch Validation Orchestrator key is required")
        self._service_key = service_key
        _record_patch_auth_diagnostic(service_key, self._base_url)
        self._transport = transport
        self._timeout = timeout

    async def generate_patch(
        self,
        incident_id: str,
        body: PatchGenerationRequestBody,
        *,
        request_id: str,
        correlation_id: str,
        idempotency_key: str,
    ) -> PatchGenerationResult:
        headers = {
            "Authorization": f"Bearer {self._service_key}",
            "X-Request-ID": request_id,
            "X-Correlation-ID": correlation_id,
            "Idempotency-Key": idempotency_key,
        }
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                response = await client.post(
                    f"{self._base_url}/api/v1/incidents/{incident_id}/patches",
                    headers=headers,
                    json=body.model_dump(mode="json"),
                )
        except httpx.HTTPError as exc:
            _record_patch_auth_diagnostic(
                self._service_key,
                self._base_url,
                f"transport_error_type={type(exc).__name__}",
            )
            raise PatchValidationClientError(
                503, "PATCH_VALIDATION_UNAVAILABLE", "Patch service unavailable"
            ) from exc

        if response.status_code not in (200, 201):
            _record_patch_auth_diagnostic(
                self._service_key, self._base_url, f"response_status={response.status_code}"
            )
            try:
                error_code = response.json().get("error", {}).get("code", "")
            except (ValueError, AttributeError):
                error_code = ""
            if error_code in _SAFE_FAILURES:
                status_code, message = _SAFE_FAILURES[error_code]
                raise PatchValidationClientError(status_code, error_code, message)
            if response.status_code == 404:
                raise PatchValidationClientError(
                    404, "PATCH_INCIDENT_NOT_FOUND", "Incident or investigation not found"
                )
            if response.status_code == 409:
                raise PatchValidationClientError(
                    409, "PATCH_CONTEXT_CONFLICT", "Investigation context does not match"
                )
            if response.status_code == 413:
                raise PatchValidationClientError(
                    413, "PATCH_REQUEST_TOO_LARGE", "Patch generation request exceeds size limit"
                )
            if response.status_code == 503:
                raise PatchValidationClientError(
                    503, "PATCH_VALIDATION_UNAVAILABLE", "Patch service unavailable"
                )
            raise PatchValidationClientError(
                502, "PATCH_GENERATION_FAILED", "Patch generation request failed"
            )

        try:
            return PatchGenerationResult.model_validate(response.json())
        except (ValueError, TypeError, ValidationError) as exc:
            raise PatchValidationClientError(
                502, "PATCH_RESPONSE_INVALID", "Patch service returned an invalid response"
            ) from exc

    async def get_patch(
        self,
        incident_id: str,
        patch_id: str,
        *,
        request_id: str,
        correlation_id: str,
    ) -> PatchGenerationResult:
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
                    f"{self._base_url}/api/v1/incidents/{incident_id}/patches/{patch_id}",
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise PatchValidationClientError(
                503, "PATCH_VALIDATION_UNAVAILABLE", "Patch service unavailable"
            ) from exc
        if response.status_code == 404:
            raise PatchValidationClientError(404, "PATCH_NOT_FOUND", "Patch proposal not found")
        if response.status_code != 200:
            raise PatchValidationClientError(
                502, "PATCH_RETRIEVAL_FAILED", "Patch service request failed"
            )
        try:
            return PatchGenerationResult.model_validate(response.json())
        except (ValueError, TypeError, ValidationError) as exc:
            raise PatchValidationClientError(
                502, "PATCH_RESPONSE_INVALID", "Patch service returned an invalid response"
            ) from exc

    async def decide_patch_approval(
        self,
        incident_id: str,
        patch_id: str,
        *,
        decision: str,
        operator_id: str,
        request_id: str,
        correlation_id: str,
    ) -> PatchGenerationResult:
        return await self._patch_decision_request(
            incident_id,
            patch_id,
            decision=decision,
            operator_id=operator_id,
            request_id=request_id,
            correlation_id=correlation_id,
        )

    async def _patch_decision_request(
        self,
        incident_id: str,
        patch_id: str,
        *,
        decision: str,
        operator_id: str,
        request_id: str,
        correlation_id: str,
    ) -> PatchGenerationResult:
        headers = {
            "Authorization": f"Bearer {self._service_key}",
            "X-Request-ID": request_id,
            "X-Correlation-ID": correlation_id,
        }
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                response = await client.post(
                    f"{self._base_url}/api/v1/incidents/{incident_id}/patches/{patch_id}/approval",
                    headers=headers,
                    json={"decision": decision, "operator_id": operator_id},
                )
        except httpx.HTTPError as exc:
            raise PatchValidationClientError(
                503, "PATCH_VALIDATION_UNAVAILABLE", "Patch service unavailable"
            ) from exc
        if response.status_code == 409:
            raise PatchValidationClientError(
                409, "PATCH_NOT_AWAITING_APPROVAL", "Patch is not awaiting an approval decision"
            )
        if response.status_code == 404:
            raise PatchValidationClientError(404, "PATCH_NOT_FOUND", "Patch proposal not found")
        if response.status_code != 200:
            raise PatchValidationClientError(502, "PATCH_APPROVAL_FAILED", "Patch decision failed")
        try:
            return PatchGenerationResult.model_validate(response.json())
        except (ValueError, TypeError, ValidationError) as exc:
            raise PatchValidationClientError(
                502, "PATCH_RESPONSE_INVALID", "Patch service returned an invalid response"
            ) from exc

    async def validate_patch(
        self,
        incident_id: str,
        patch_id: str,
        *,
        request_id: str,
        correlation_id: str,
        timeout: float = 900.0,
    ) -> PatchValidationResult:
        headers = {
            "Authorization": f"Bearer {self._service_key}",
            "X-Request-ID": request_id,
            "X-Correlation-ID": correlation_id,
        }
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=timeout
            ) as client:
                response = await client.post(
                    f"{self._base_url}/api/v1/incidents/{incident_id}/patches/{patch_id}/validations",
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise PatchValidationClientError(
                503, "PATCH_VALIDATION_UNAVAILABLE", "Patch validation service unavailable"
            ) from exc
        if response.status_code != 200:
            raise PatchValidationClientError(
                502, "PATCH_VALIDATION_REQUEST_FAILED", "Patch validation request failed"
            )
        try:
            return PatchValidationResult.model_validate(response.json())
        except (ValueError, TypeError, ValidationError) as exc:
            raise PatchValidationClientError(
                502, "PATCH_VALIDATION_RESPONSE_INVALID", "Patch validation returned an invalid response"
            ) from exc
