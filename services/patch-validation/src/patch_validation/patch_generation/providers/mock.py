"""Deterministic patch provider for local demos and automated tests."""

from __future__ import annotations

from difflib import unified_diff
from enum import Enum

from patch_validation.patch_generation.providers.base import PatchGenerationProvider
from patch_validation.patch_generation.providers.exceptions import (
    PatchProviderResponseError,
    PatchProviderUnavailableError,
)
from patch_validation.patch_generation.schemas import (
    PatchGenerationOutput,
    PatchGenerationRequest,
)


class MockPatchFailureMode(str, Enum):
    SUCCESS = "SUCCESS"
    UNAVAILABLE = "UNAVAILABLE"
    MALFORMED = "MALFORMED"


class MockPatchProvider(PatchGenerationProvider):
    def __init__(self, failure_mode: MockPatchFailureMode = MockPatchFailureMode.SUCCESS):
        self.failure_mode = failure_mode
        self.last_request: PatchGenerationRequest | None = None

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return "deterministic-mock-patch-v1"

    @property
    def prompt_version(self) -> str:
        return "mock-patch-generation-v1"

    async def generate_patch(
        self, request: PatchGenerationRequest
    ) -> PatchGenerationOutput:
        self.last_request = request
        if self.failure_mode == MockPatchFailureMode.UNAVAILABLE:
            raise PatchProviderUnavailableError("mock provider unavailable")
        if self.failure_mode == MockPatchFailureMode.MALFORMED:
            raise PatchProviderResponseError("mock provider returned invalid output")

        source_file = request.source_context[0]
        old_lines = source_file.content.splitlines()
        comment_prefix = (
            "//"
            if source_file.path.endswith((".js", ".ts", ".jsx", ".tsx"))
            else "#"
        )
        new_lines = [
            *old_lines,
            f"{comment_prefix} Proposed change from deterministic mock.",
        ]
        hunk = list(
            unified_diff(
                old_lines,
                new_lines,
                fromfile=f"a/{source_file.path}",
                tofile=f"b/{source_file.path}",
                lineterm="",
            )
        )
        diff = (
            f"diff --git a/{source_file.path} b/{source_file.path}\n"
            + "\n".join(hunk)
            + "\n"
        )
        return PatchGenerationOutput(
            description="Deterministic mock proposal; review and validate before use.",
            patch_diff=diff,
            source_revision=request.source_revision,
            risk_level="UNKNOWN",
        )
