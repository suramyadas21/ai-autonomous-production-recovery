"""API-key authentication for the AI Investigation Service."""

from __future__ import annotations

import os

from fastapi import HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


_bearer = HTTPBearer(auto_error=False)


async def get_authenticated_user(
    credentials: HTTPAuthorizationCredentials | None = Security(_bearer),
):
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    keys: dict[str, str] = {}
    test_key = os.environ.get("AI_INVESTIGATION_TEST_OPERATOR_KEY", "")
    if test_key:
        keys[test_key] = "test-operator"

    for name, value in os.environ.items():
        if name.startswith("AI_INVESTIGATION_KEY_"):
            keys[value] = name.removeprefix("AI_INVESTIGATION_KEY_").lower()

    subject = keys.get(credentials.credentials)
    if subject is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    return subject
