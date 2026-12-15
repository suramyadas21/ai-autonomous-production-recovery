"""Authentication for the Core API workflow entry into the Orchestrator."""

from __future__ import annotations

import hmac
import hashlib
import uuid
from pathlib import Path

from fastapi import HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from shared.config import get_settings

_bearer = HTTPBearer(auto_error=False)


def _record_dispatch_auth_diagnostic(
    configured_key: str,
    credentials: HTTPAuthorizationCredentials | None,
) -> None:
    """Record expected and received fingerprints without exposing credentials."""
    expected_fp = hashlib.sha256(configured_key.encode("utf-8")).hexdigest()[:12] if configured_key else "NOT CONFIGURED"
    received_key = credentials.credentials if credentials is not None else ""
    received_fp = hashlib.sha256(received_key.encode("utf-8")).hexdigest()[:12] if received_key else "NOT PRESENT"
    scheme = credentials.scheme if credentials is not None else "NONE"
    message = (
        "Orchestrator dispatch auth: "
        f"expected_configured={bool(configured_key)} expected_sha256_12={expected_fp} "
        f"authorization_header_present={credentials is not None} authorization_scheme={scheme} "
        f"received_sha256_12={received_fp} credential_match="
        f"{bool(configured_key) and hmac.compare_digest(received_key, configured_key)}"
    )
    print(message)
    try:
        directory = Path.cwd() / "demo" / "run-reports"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"auth-fingerprint-orchestrator-dispatch-{uuid.uuid4().hex}.log").write_text(
            message + "\n", encoding="utf-8", newline="\n"
        )
    except OSError:
        pass


async def require_workflow_caller(
    credentials: HTTPAuthorizationCredentials | None = Security(_bearer),
) -> None:
    """Accept only the configured Core API-to-Orchestrator service key."""

    configured_key = get_settings().recovery_orchestrator_dispatch_key
    _record_dispatch_auth_diagnostic(configured_key, credentials)
    if not configured_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Workflow dispatch authentication is not configured",
        )
    if credentials is None or not hmac.compare_digest(
        credentials.credentials.encode("utf-8"), configured_key.encode("utf-8")
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
