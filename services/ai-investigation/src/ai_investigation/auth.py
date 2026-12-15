"""API-key authentication for the AI Investigation Service."""

from __future__ import annotations

import os
import hashlib
import uuid
from pathlib import Path

from fastapi import HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


_bearer = HTTPBearer(auto_error=False)


def _record_orchestrator_auth_diagnostic(received_key: str, subject: str | None) -> None:
    """Record expected and received fingerprints without exposing credentials."""
    expected = os.environ.get("AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR", "")
    test_operator_key = os.environ.get("AI_INVESTIGATION_TEST_OPERATOR_KEY", "")
    patch_validation_key = os.environ.get("AI_INVESTIGATION_KEY_PATCH_VALIDATION", "")
    expected_fp = hashlib.sha256(expected.encode("utf-8")).hexdigest()[:12] if expected else "NOT CONFIGURED"
    received_fp = hashlib.sha256(received_key.encode("utf-8")).hexdigest()[:12] if received_key else "NOT PRESENT"
    message = (
        "AI Investigation Orchestrator auth: "
        f"expected_configured={bool(expected)} expected_sha256_12={expected_fp} "
        f"authorization_header_present={bool(received_key)} authorization_scheme=Bearer "
        f"received_sha256_12={received_fp} credential_match={bool(expected) and expected == received_key} "
        f"test_operator_configured={bool(test_operator_key)} test_operator_sha256_12="
        f"{hashlib.sha256(test_operator_key.encode('utf-8')).hexdigest()[:12] if test_operator_key else 'NOT CONFIGURED'} "
        f"test_operator_match={bool(test_operator_key) and test_operator_key == received_key} "
        f"patch_validation_expected_configured={bool(patch_validation_key)} "
        f"patch_validation_expected_sha256_12={hashlib.sha256(patch_validation_key.encode('utf-8')).hexdigest()[:12] if patch_validation_key else 'NOT CONFIGURED'} "
        f"patch_validation_match={bool(patch_validation_key) and patch_validation_key == received_key} "
        f"authenticated={subject is not None}"
    )
    print(message)
    try:
        directory = Path.cwd() / "demo" / "run-reports"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"auth-fingerprint-ai-orchestrator-auth-{uuid.uuid4().hex}.log").write_text(
            message + "\n", encoding="utf-8", newline="\n"
        )
    except OSError:
        pass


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
    _record_orchestrator_auth_diagnostic(credentials.credentials, subject)
    if subject is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    return subject
