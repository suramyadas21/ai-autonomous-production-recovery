"""Request and provider-output schemas for AI patch proposals."""

from __future__ import annotations

from pathlib import PurePosixPath
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def validate_relative_file_path(value: str) -> str:
    path = PurePosixPath(value)
    if (
        not value
        or value.startswith("/")
        or "\\" in value
        or ":" in value
        or any(ord(char) < 32 for char in value)
        or any(part in {"", ".", ".."} for part in path.parts)
        or ".git" in path.parts
        or value != path.as_posix()
    ):
        raise ValueError("file paths must be normalized relative paths")
    return value


class InvestigationFindings(BaseModel):
    probable_root_cause: str = Field(min_length=1, max_length=4000)
    findings: list[str]
    recommended_actions: list[str]
    relevant_files: list[str]
    confidence: float | None = Field(ge=0.0, le=1.0)
    potential_risks: list[str]
    missing_information: list[str]

    @field_validator("relevant_files")
    @classmethod
    def validate_relevant_files(cls, values: list[str]) -> list[str]:
        return [validate_relative_file_path(value) for value in values]


class SourceContextFile(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str = Field(max_length=65536)

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        return validate_relative_file_path(value)


class PatchGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    investigation_id: UUID
    source_revision: str = Field(min_length=1, max_length=255)
    source_context_reference: str = Field(min_length=1, max_length=500)
    investigation_findings: InvestigationFindings
    source_context: list[SourceContextFile] = Field(min_length=1)

    @field_validator("source_context")
    @classmethod
    def source_context_paths_must_be_unique(
        cls, values: list[SourceContextFile]
    ) -> list[SourceContextFile]:
        paths = [item.path for item in values]
        if len(paths) != len(set(paths)):
            raise ValueError("source context paths must be unique")
        return values


class PatchGenerationOutput(BaseModel):
    """Structured patch proposal emitted by an AI provider."""

    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, max_length=4000)
    patch_diff: str = Field(min_length=1)
    source_revision: str = Field(min_length=1, max_length=255)
    risk_level: str | None = Field(default=None, max_length=50)


class PatchGenerationResponse(BaseModel):
    patch_id: UUID
    incident_id: UUID
    investigation_id: UUID
    patch_version: int
    source_revision: str
    generation_status: str
    status: str
    description: str | None
    patch_diff: str | None
    risk_level: str | None
    provider_name: str | None
    model_name: str | None
    prompt_version: str | None
    request_id: str
    correlation_id: str
