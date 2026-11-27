"""Isolated validation runner contract.

The service deliberately has no host-process fallback. Until a sandbox executor
is configured, a structurally sound proposal ends as an infrastructure transient
and cannot receive a PASSED result.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class ValidationInfrastructureError(Exception):
    """The configured isolation or test infrastructure could not run checks."""


@dataclass(frozen=True)
class CheckResult:
    passed: bool
    evidence: dict


@dataclass(frozen=True)
class ValidationCheckResults:
    unit: CheckResult
    integration: CheckResult
    contract: CheckResult
    security: CheckResult


class IsolatedValidationRunner(Protocol):
    is_available: bool

    async def run(self, *, patch_id: str, patch_version: int, patch_diff: str,
                  source_revision: str) -> ValidationCheckResults: ...


class UnconfiguredValidationRunner:
    is_available = False

    async def run(self, **kwargs) -> ValidationCheckResults:
        raise ValidationInfrastructureError("Isolated validation environment is unavailable")


def get_validation_runner() -> IsolatedValidationRunner:
    """Return the configured sandbox runner; never execute commands on the host."""
    return UnconfiguredValidationRunner()
