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
    def __init__(
        self,
        failure_mode: MockPatchFailureMode = MockPatchFailureMode.SUCCESS,
        demo_fixed_content: str = "",
        demo_target_path: str = "",
    ):
        self.failure_mode = failure_mode
        self.demo_fixed_content = demo_fixed_content
        self.demo_target_path = demo_target_path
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

        # The SME demo has a deterministic, behavior-changing repair. Keep it
        # available even when optional demo fixture configuration is absent.
        dashboard_file = next(
            (
                source_file
                for source_file in request.source_context
                if source_file.path.replace("\\", "/").endswith(
                    "src/lib/dashboard-data.mjs"
                )
            ),
            None,
        )
        if dashboard_file is not None:
            fixed_content = self._repair_dashboard_null_inputs(dashboard_file.content)
            hunk = list(
                unified_diff(
                    dashboard_file.content.splitlines(),
                    fixed_content.splitlines(),
                    fromfile=f"a/{dashboard_file.path}",
                    tofile=f"b/{dashboard_file.path}",
                    lineterm="",
                )
            )
            diff = (
                f"diff --git a/{dashboard_file.path} b/{dashboard_file.path}\n"
                + "\n".join(hunk)
                + "\n"
            )
            return PatchGenerationOutput(
                description=(
                    "Handle unavailable dashboard data safely in item extraction "
                    "and readiness checks"
                ),
                patch_diff=diff,
                source_revision=request.source_revision,
                risk_level="LOW",
            )

        # Demo mode: generate real diff from fixed content if configured
        if self.demo_fixed_content and self.demo_target_path:
            # Find matching source file in request
            target_file = None
            for sf in request.source_context:
                if sf.path == self.demo_target_path or sf.path.endswith(self.demo_target_path):
                    target_file = sf
                    break

            if target_file:
                old_lines = target_file.content.splitlines(keepends=False)
                new_lines = self.demo_fixed_content.splitlines(keepends=False)
                hunk = list(
                    unified_diff(
                        old_lines,
                        new_lines,
                        fromfile=f"a/{self.demo_target_path}",
                        tofile=f"b/{self.demo_target_path}",
                        lineterm="",
                    )
                )
                diff = (
                    f"diff --git a/{self.demo_target_path} b/{self.demo_target_path}\n"
                    + "\n".join(hunk)
                    + "\n"
                )
                return PatchGenerationOutput(
                    description=f"Add null guards to {self.demo_target_path} to prevent TypeError on null data",
                    patch_diff=diff,
                    source_revision=request.source_revision,
                    risk_level="LOW",
                )

        # Default mock behavior: append a comment
        source_file = request.source_context[0]
        old_lines = source_file.content.splitlines()
        comment_prefix = (
            "//"
            if source_file.path.endswith((".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx"))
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

    @staticmethod
    def _repair_dashboard_null_inputs(source: str) -> str:
        extract_signature = "export function extractDashboardItems(data) {"
        ready_signature = "export function isDashboardReady(data) {"
        extract_return = "  return data.items.map(item => ({"
        ready_return = "  return data.items && data.items.length > 0;"
        replacements = (
            (extract_signature, extract_signature + "\n  if (!data || !Array.isArray(data.items)) return [];"),
            (ready_signature, ready_signature + "\n  if (!data || !Array.isArray(data.items)) return false;"),
            (ready_return, "  return data.items.length > 0;"),
        )
        repaired = source
        for original, replacement in replacements:
            if repaired.count(original) != 1:
                raise PatchProviderResponseError(
                    "dashboard source does not match the deterministic repair shape"
                )
            repaired = repaired.replace(original, replacement, 1)
        if repaired == source:
            raise PatchProviderResponseError("deterministic dashboard repair made no changes")
        return repaired
