"""API contracts for independent patch validation."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


ValidationOutcome = Literal["PASSED", "FAILED", "ABANDONED", "BLOCKED"]
PersistedValidationStatus = Literal["PASSED", "FAILED", "ABANDONED"]


class ValidationResponse(BaseModel):
    """A BLOCKED outcome is an API response only and has no ValidationRun."""

    model_config = ConfigDict(extra="forbid")

    outcome: ValidationOutcome
    validation_id: UUID | None
    validation_status: PersistedValidationStatus | None
    patch_id: UUID
    patch_version: int | None
    source_revision: str | None
    failure_category: Literal["SUBSTANTIVE", "INFRASTRUCTURE_TRANSIENT"] | None
    test_results: dict[str, dict] | None
    evidence: dict[str, str | int | bool | list[str]]
    details: str | None
    request_id: str
    correlation_id: str
