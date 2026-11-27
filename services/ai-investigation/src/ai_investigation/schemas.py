"""Pydantic schemas for AI investigation provider input and output.

These schemas belong to the AI Investigation Service boundary. They intentionally
contain no provider credentials, patch fields, or orchestration behavior.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class InvestigationInput(BaseModel):
    """Structured evidence supplied for an incident investigation."""

    incident_id: str = Field(..., min_length=1)
    application_name: str = Field(..., min_length=1, max_length=255)
    environment: str = Field(..., min_length=1, max_length=100)
    error_type: str = Field(..., min_length=1, max_length=255)
    error_message: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1, max_length=50)
    evidence: dict[str, Any] | None = None
    source_revision: str | None = Field(default=None, max_length=255)
    correlation_id: str | None = Field(default=None, max_length=100)


class InvestigationEvidenceItem(BaseModel):
    """Evidence item forwarded through the service contract."""

    evidence_type: str
    evidence_reference: str
    evidence_metadata: dict[str, Any] | None = None


class InvestigationRequest(BaseModel):
    """Incident context and evidence supplied by the Recovery Orchestrator."""

    application_name: str = Field(..., min_length=1, max_length=255)
    environment: str = Field(..., min_length=1, max_length=100)
    error_type: str = Field(..., min_length=1, max_length=255)
    error_message: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1, max_length=50)
    evidence: list[InvestigationEvidenceItem] = Field(default_factory=list)
    source_revision: str | None = Field(default=None, max_length=255)


class InvestigationOutput(BaseModel):
    """Validated structured result returned by an AI investigation provider.

    Empty or incomplete incident evidence is allowed. The provider may report
    uncertainty and missing information rather than inventing a conclusion.
    """

    probable_root_cause: str = Field(..., min_length=1)
    confidence: float | None = Field(..., ge=0.0, le=1.0)
    findings: list[str]
    recommended_actions: list[str]
    relevant_files: list[str]
    potential_risks: list[str]
    missing_information: list[str]
    requires_human_review: bool = False
    provider_name: str = Field(..., min_length=1, max_length=100)
    model_name: str = Field(..., min_length=1, max_length=100)
    prompt_version: str | None = Field(default=None, max_length=50)


class InvestigationResponse(BaseModel):
    """Persisted investigation result returned by the service API."""

    investigation_id: str
    incident_id: str
    probable_root_cause: str
    confidence: float | None
    findings: list[str]
    recommended_actions: list[str]
    relevant_files: list[str]
    potential_risks: list[str]
    missing_information: list[str]
    requires_human_review: bool
    provider_name: str
    model_name: str
    prompt_version: str | None
    request_id: str
    correlation_id: str


class InvestigationRecordResponse(BaseModel):
    """Persisted fields used by downstream services to verify ownership."""

    investigation_id: str
    incident_id: str
    source_revision: str | None
    probable_root_cause: str
    confidence: float | None
    findings: list[str]
    recommended_actions: list[str]
    relevant_files: list[str]
    potential_risks: list[str]
    missing_information: list[str]
    requires_human_review: bool
    provider_name: str
    model_name: str
    prompt_version: str | None
    request_id: str
    correlation_id: str


class InvestigationErrorDetail(BaseModel):
    code: str
    message: str


class InvestigationErrorResponse(BaseModel):
    error: InvestigationErrorDetail
    request_id: str
    correlation_id: str
