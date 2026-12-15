"""Configurable API key authentication for the initial local implementation.

design.md §6.2: 'The initial local implementation shall use configurable
authentication. The architecture shall allow future integration with an
enterprise identity provider.'

architecture-design.md §6.2: 'The initial implementation will use a
configurable authentication mechanism suitable for local demonstration.
Authentication must be designed so that an enterprise identity provider
can be integrated later.'

The initial mechanism uses a static API key supplied through the
CORE_API_KEY environment variable. Each key carries a role.
Callers supply the key in the Authorization header:
    Authorization: Bearer <api_key>

The design is intentionally thin — it establishes the authorization
boundary (backend enforces roles, frontend buttons are not controls)
without requiring a full identity provider for local demonstration.

The auth layer is behind a FastAPI dependency so it can be replaced
with JWT/OAuth2 without touching the router or business logic.
"""

from __future__ import annotations

import hashlib
import uuid
from enum import Enum
from pathlib import Path

from fastapi import HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from shared.config import get_settings


class UserRole(str, Enum):
    """Roles recognised by the platform.

    architecture-design.md §6.3.
    """

    ADMINISTRATOR = "administrator"
    APPROVER = "approver"
    OPERATOR = "operator"
    AUDITOR = "auditor"


class AuthenticatedUser:
    """Represents a successfully authenticated caller."""

    def __init__(self, subject: str, role: UserRole):
        self.subject = subject
        self.role = role


_bearer = HTTPBearer(auto_error=False)


def _record_orchestrator_auth_diagnostic(received_key: str, user: "AuthenticatedUser | None") -> None:
    """Record service-key matching evidence without logging either key."""
    import os

    configured = os.environ.get("CORE_API_KEY_RECOVERY_ORCHESTRATOR", "")
    expected_key, separator, expected_role = configured.partition(":")
    expected_fp = hashlib.sha256(expected_key.encode("utf-8")).hexdigest()[:12] if expected_key else "NOT CONFIGURED"
    credential_fp = hashlib.sha256(configured.encode("utf-8")).hexdigest()[:12] if configured else "NOT CONFIGURED"
    received_fp = hashlib.sha256(received_key.encode("utf-8")).hexdigest()[:12] if received_key else "NOT PRESENT"
    message = (
        "Core API Orchestrator service auth: "
        f"expected_configured={bool(expected_key and separator and expected_role)} "
        f"expected_sha256_12={expected_fp} configured_credential_sha256_12={credential_fp} "
        f"role_valid={expected_role.lower() in {role.value for role in UserRole}} received_sha256_12={received_fp} "
        f"credential_match={bool(expected_key) and expected_key == received_key} "
        "authorization_header_present=" + str(bool(received_key)) + " authorization_scheme=Bearer "
        f"authenticated_role={user.role.value if user else 'NONE'}"
    )
    print(message)
    try:
        directory = Path.cwd() / "demo" / "run-reports"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"auth-fingerprint-core-api-orchestrator-auth-{uuid.uuid4().hex}.log").write_text(
            message + "\n", encoding="utf-8", newline="\n"
        )
    except OSError:
        pass


def _get_key_map() -> dict[str, AuthenticatedUser]:
    """Build the key→user map from environment configuration.

    Keys are configured as: CORE_API_KEY_<NAME>=<key>:<role>
    Example .env entries:
        CORE_API_KEY_ADMIN=secret-admin-key:administrator
        CORE_API_KEY_OPS=secret-ops-key:operator

    Mock keys for testing (no real credentials):
        test-operator-key → Operator role
        test-admin-key    → Administrator role
    """
    import os

    key_map: dict[str, AuthenticatedUser] = {}

    # Built-in test keys (active only when explicitly set, never hardcoded secrets)
    test_operator = os.environ.get("CORE_API_TEST_OPERATOR_KEY", "")
    test_admin = os.environ.get("CORE_API_TEST_ADMIN_KEY", "")
    if test_operator:
        key_map[test_operator] = AuthenticatedUser("test-operator", UserRole.OPERATOR)
    if test_admin:
        key_map[test_admin] = AuthenticatedUser("test-admin", UserRole.ADMINISTRATOR)

    # Production keys from environment
    for name, value in os.environ.items():
        if name.startswith("CORE_API_KEY_"):
            parts = value.split(":", 1)
            if len(parts) == 2:
                key, role_str = parts
                try:
                    role = UserRole(role_str.lower())
                    subject = name.removeprefix("CORE_API_KEY_").lower()
                    key_map[key] = AuthenticatedUser(subject, role)
                except ValueError:
                    pass  # Ignore misconfigured entries safely

    return key_map


async def get_authenticated_user(
    credentials: HTTPAuthorizationCredentials | None = Security(_bearer),
) -> AuthenticatedUser:
    """FastAPI dependency: authenticate the request.

    Returns an AuthenticatedUser on success.
    Raises HTTP 401 when no valid credential is supplied.

    Does not expose which keys exist or what roles they carry.
    """
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    key_map = _get_key_map()
    user = key_map.get(credentials.credentials)
    _record_orchestrator_auth_diagnostic(credentials.credentials, user)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or unrecognised credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_role(*roles: UserRole):
    """Return a FastAPI dependency that enforces one of the given roles.

    Usage::

        @router.post("/", dependencies=[Depends(require_role(UserRole.OPERATOR))])
        async def create_incident(...): ...

    architecture-design.md §6.3: role permissions are checked by the backend
    for every protected operation.
    """

    async def _check(user: AuthenticatedUser = Security(get_authenticated_user)) -> AuthenticatedUser:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role.value}' is not permitted to perform this operation",
            )
        return user

    return _check
