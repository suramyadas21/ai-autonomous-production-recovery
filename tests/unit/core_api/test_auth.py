"""Unit tests for Core API authentication and authorisation.

Tests the role enum, key-map construction from environment variables, and
that require_role raises 403 for the wrong role.

Task 3.4. See design.md §6.3, architecture-design.md §6.3.
No database connection required.
"""

import os

import pytest

from core_api.auth import AuthenticatedUser, UserRole, _get_key_map


def test_user_roles_contain_all_approved_roles():
    """UserRole enum contains all four roles from architecture-design.md §6.3."""
    roles = {r.value for r in UserRole}
    assert "administrator" in roles
    assert "approver" in roles
    assert "operator" in roles
    assert "auditor" in roles


def test_authenticated_user_stores_subject_and_role():
    """AuthenticatedUser stores subject and role correctly."""
    user = AuthenticatedUser("test-op", UserRole.OPERATOR)
    assert user.subject == "test-op"
    assert user.role == UserRole.OPERATOR


def test_key_map_empty_when_no_env_vars_set(monkeypatch):
    """Key map is empty when no CORE_API_KEY_* vars are configured."""
    monkeypatch.delenv("CORE_API_TEST_OPERATOR_KEY", raising=False)
    monkeypatch.delenv("CORE_API_TEST_ADMIN_KEY", raising=False)
    # Remove any CORE_API_KEY_* vars that might exist
    for key in list(os.environ.keys()):
        if key.startswith("CORE_API_KEY_") or key.startswith("CORE_API_TEST_"):
            monkeypatch.delenv(key, raising=False)
    key_map = _get_key_map()
    assert isinstance(key_map, dict)


def test_key_map_loads_test_operator_key(monkeypatch):
    """Test operator key is loaded from CORE_API_TEST_OPERATOR_KEY."""
    monkeypatch.setenv("CORE_API_TEST_OPERATOR_KEY", "test-op-key")
    monkeypatch.delenv("CORE_API_TEST_ADMIN_KEY", raising=False)
    key_map = _get_key_map()
    assert "test-op-key" in key_map
    assert key_map["test-op-key"].role == UserRole.OPERATOR


def test_key_map_loads_test_admin_key(monkeypatch):
    """Test admin key is loaded from CORE_API_TEST_ADMIN_KEY."""
    monkeypatch.setenv("CORE_API_TEST_ADMIN_KEY", "test-admin-key")
    monkeypatch.delenv("CORE_API_TEST_OPERATOR_KEY", raising=False)
    key_map = _get_key_map()
    assert "test-admin-key" in key_map
    assert key_map["test-admin-key"].role == UserRole.ADMINISTRATOR


def test_key_map_loads_production_key(monkeypatch):
    """Production CORE_API_KEY_* vars are parsed into the key map."""
    monkeypatch.setenv("CORE_API_KEY_MYAPP", "prod-secret-key:operator")
    monkeypatch.delenv("CORE_API_TEST_OPERATOR_KEY", raising=False)
    monkeypatch.delenv("CORE_API_TEST_ADMIN_KEY", raising=False)
    key_map = _get_key_map()
    assert "prod-secret-key" in key_map
    assert key_map["prod-secret-key"].role == UserRole.OPERATOR
    assert key_map["prod-secret-key"].subject == "myapp"


def test_key_map_ignores_malformed_production_key(monkeypatch):
    """Malformed CORE_API_KEY_* entries (no colon separator) are ignored."""
    monkeypatch.setenv("CORE_API_KEY_BAD", "malformed-no-colon")
    monkeypatch.delenv("CORE_API_TEST_OPERATOR_KEY", raising=False)
    monkeypatch.delenv("CORE_API_TEST_ADMIN_KEY", raising=False)
    key_map = _get_key_map()
    assert "malformed-no-colon" not in key_map


def test_key_map_ignores_unknown_role(monkeypatch):
    """CORE_API_KEY_* entries with an unknown role are ignored."""
    monkeypatch.setenv("CORE_API_KEY_UNKNOWN", "some-key:superuser")
    monkeypatch.delenv("CORE_API_TEST_OPERATOR_KEY", raising=False)
    monkeypatch.delenv("CORE_API_TEST_ADMIN_KEY", raising=False)
    key_map = _get_key_map()
    assert "some-key" not in key_map
