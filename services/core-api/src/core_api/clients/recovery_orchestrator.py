"""HTTP client for workflow dispatch owned by the Recovery Orchestrator."""

from __future__ import annotations

import hashlib
import httpx
import uuid
from pathlib import Path
from typing import Any


def _record_dispatch_auth_diagnostic(
    key: str, headers: dict[str, str], base_url: str
) -> None:
    """Record safe dispatch-auth metadata temporarily for local demo diagnosis."""
    fingerprint = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12] if key else "NOT CONFIGURED"
    authorization = headers.get("Authorization", "")
    scheme = authorization.partition(" ")[0] if authorization else "NONE"
    message = (
        "Core API dispatch auth: "
        f"configured={bool(key)} sha256_12={fingerprint} "
        f"authorization_header_present={bool(authorization)} authorization_scheme={scheme} "
        f"orchestrator_base_url={base_url}"
    )
    print(message)
    try:
        directory = Path.cwd() / "demo" / "run-reports"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"auth-fingerprint-core-api-dispatch-{uuid.uuid4().hex}.log").write_text(
            message + "\n", encoding="utf-8", newline="\n"
        )
    except OSError:
        pass


class RecoveryOrchestratorUnavailable(Exception):
    """Raised when the Orchestrator cannot be reached."""


class RecoveryOrchestratorClient:
    def __init__(
        self,
        *,
        base_url: str,
        dispatch_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 45.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._dispatch_key = dispatch_key
        self._transport = transport
        self._timeout = timeout

    async def start_investigation(
        self,
        incident_id: str,
        *,
        source_revision: str | None,
        request_id: str,
        correlation_id: str,
        idempotency_key: str,
    ) -> httpx.Response:
        """Forward the existing investigation contract and trace headers."""
        headers = {
            "Authorization": f"Bearer {self._dispatch_key}",
            "X-Request-ID": request_id,
            "X-Correlation-ID": correlation_id,
            "Idempotency-Key": idempotency_key,
        }
        _record_dispatch_auth_diagnostic(self._dispatch_key, headers, self._base_url)
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                return await client.post(
                    f"{self._base_url}/api/v1/incidents/{incident_id}/investigations",
                    headers=headers,
                    json={"source_revision": source_revision},
                )
        except httpx.HTTPError as exc:
            raise RecoveryOrchestratorUnavailable from exc

    async def request_patch_generation(
        self,
        incident_id: str,
        body: dict[str, Any],
        *,
        request_id: str,
        correlation_id: str,
        idempotency_key: str,
    ) -> httpx.Response:
        return await self._request(
            "POST",
            f"/api/v1/incidents/{incident_id}/patches",
            body=body,
            request_id=request_id,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
            timeout=120.0,
        )

    async def get_patch(
        self,
        incident_id: str,
        patch_id: str,
        *,
        request_id: str,
        correlation_id: str,
    ) -> httpx.Response:
        return await self._request(
            "GET",
            f"/api/v1/incidents/{incident_id}/patches/{patch_id}",
            request_id=request_id,
            correlation_id=correlation_id,
        )

    async def validate_patch(
        self,
        incident_id: str,
        patch_id: str,
        *,
        request_id: str,
        correlation_id: str,
    ) -> httpx.Response:
        return await self._request(
            "POST",
            f"/api/v1/incidents/{incident_id}/patches/{patch_id}/validations",
            request_id=request_id,
            correlation_id=correlation_id,
            timeout=950.0,
        )

    async def decide_patch_approval(
        self,
        incident_id: str,
        patch_id: str,
        *,
        decision: str,
        operator_id: str,
        request_id: str,
        correlation_id: str,
    ) -> httpx.Response:
        return await self._request(
            "POST",
            f"/api/v1/incidents/{incident_id}/patches/{patch_id}/approval",
            body={"decision": decision, "operator_id": operator_id},
            request_id=request_id,
            correlation_id=correlation_id,
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        request_id: str,
        correlation_id: str,
        body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        timeout: float | None = None,
    ) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {self._dispatch_key}",
            "X-Request-ID": request_id,
            "X-Correlation-ID": correlation_id,
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=timeout or self._timeout,
            ) as client:
                return await client.request(
                    method,
                    f"{self._base_url}{path}",
                    headers=headers,
                    json=body,
                )
        except httpx.HTTPError as exc:
            raise RecoveryOrchestratorUnavailable from exc
