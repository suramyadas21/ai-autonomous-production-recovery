"""Deterministic mock implementation of the AI investigation provider.

Failure behavior is injected through MockProviderConfig. No test-only behavior
is represented in InvestigationInput or the investigation request API.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from ai_investigation.evidence import sanitize_investigation_input
from ai_investigation.providers.base import AIInvestigationProvider
from ai_investigation.providers.exceptions import (
    AIProviderResponseError,
    AIProviderUnavailableError,
)
from ai_investigation.schemas import InvestigationInput, InvestigationOutput

logger = logging.getLogger(__name__)


class MockFailureMode(str, Enum):
    """Explicit failure behavior for deterministic provider tests."""

    SUCCESS = "SUCCESS"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    MALFORMED_RESPONSE = "MALFORMED_RESPONSE"


@dataclass(frozen=True)
class MockProviderConfig:
    """Injected test/configuration mechanism for mock provider behavior."""

    failure_mode: MockFailureMode = MockFailureMode.SUCCESS
    model_name: str = "deterministic-mock-v1"
    demo_output_file: str = ""  # Optional path to JSON file with preconfigured output


class MockAIProvider(AIInvestigationProvider):
    """Deterministic provider used for automated tests and local development."""

    def __init__(self, config: MockProviderConfig | None = None) -> None:
        self._config = config or MockProviderConfig()
        self.last_sanitized_request: InvestigationInput | None = None

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return self._config.model_name

    async def investigate(self, request: InvestigationInput) -> InvestigationOutput:
        sanitized_request = sanitize_investigation_input(request)
        self.last_sanitized_request = sanitized_request

        if self._config.failure_mode == MockFailureMode.PROVIDER_UNAVAILABLE:
            raise AIProviderUnavailableError("The mock provider was configured to fail")

        if self._config.failure_mode == MockFailureMode.MALFORMED_RESPONSE:
            raise AIProviderResponseError("The mock provider returned malformed output")

        # Demo mode: read preconfigured output from JSON file if configured.
        # Only active when demo_output_file is explicitly set in MockProviderConfig.
        if self._config.demo_output_file:
            demo_path = Path(self._config.demo_output_file)
            if not demo_path.is_absolute():
                # Resolve relative demo paths from the repository root, not an
                # arbitrary service-window working directory.
                project_root = Path(__file__).resolve().parents[5]
                demo_path = project_root / demo_path
            try:
                data = json.loads(demo_path.read_text(encoding="utf-8"))
                return InvestigationOutput(**data)
            except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
                logger.error(
                    "Configured AI investigation fixture could not be loaded: %s (%s)",
                    demo_path,
                    type(exc).__name__,
                )
                raise AIProviderResponseError(
                    "The configured AI investigation fixture is unavailable or invalid"
                ) from exc

        evidence_missing = not sanitized_request.evidence
        missing_information = (
            ["No incident evidence was supplied"] if evidence_missing else []
        )

        return InvestigationOutput(
            probable_root_cause="Unable to determine a definitive root cause",
            confidence=0.5,
            findings=["The deterministic mock provider found no definitive cause"],
            recommended_actions=["Collect additional incident evidence"],
            relevant_files=[],
            potential_risks=["Confidence is limited without sufficient evidence"],
            missing_information=missing_information,
            requires_human_review=True,
            provider_name=self.provider_name,
            model_name=self.model_name,
            prompt_version="mock-investigation-v1",
        )
