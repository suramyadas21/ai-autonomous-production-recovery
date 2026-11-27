"""Authentication for the Core API workflow entry into the Orchestrator."""

from __future__ import annotations

import hmac

from fastapi import HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from shared.config import get_settings

_bearer = HTTPBearer(auto_error=False)


async def require_workflow_caller(
    credentials: HTTPAuthorizationCredentials | None = Security(_bearer),
) -> None:
    """Accept only the configured Core API-to-Orchestrator service key."""

    configured_key = get_settings().recovery_orchestrator_dispatch_key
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
