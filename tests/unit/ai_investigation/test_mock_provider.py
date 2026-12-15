"""Unit tests for the deterministic AI investigation mock provider."""

import pytest
from pydantic import ValidationError

from ai_investigation.providers import (
    MockAIProvider,
    MockFailureMode,
    MockProviderConfig,
)
from ai_investigation.providers.exceptions import (
    AIProviderResponseError,
    AIProviderUnavailableError,
)
from ai_investigation.schemas import InvestigationInput, InvestigationOutput


def make_input(*, evidence: dict | None = None) -> InvestigationInput:
    """Create a valid investigation request for provider tests."""
    return InvestigationInput(
        incident_id="9a000000-0000-4000-8000-000000000001",
        application_name="demo-web-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Application failed to render",
        source="frontend",
        evidence=evidence,
        source_revision="test-revision",
        correlation_id="test-correlation-id",
    )


@pytest.mark.asyncio
async def test_mock_provider_success():
    provider = MockAIProvider()

    result = await provider.investigate(make_input(evidence={"route": "/dashboard"}))

    assert isinstance(result, InvestigationOutput)
    assert result.provider_name == "mock"
    assert result.model_name == "deterministic-mock-v1"
    assert result.probable_root_cause
    assert result.findings


@pytest.mark.asyncio
async def test_mock_provider_is_deterministic():
    provider = MockAIProvider()
    request = make_input(evidence={"route": "/dashboard"})

    first = await provider.investigate(request)
    second = await provider.investigate(request)

    assert first == second


@pytest.mark.asyncio
async def test_mock_provider_metadata():
    provider = MockAIProvider(
        MockProviderConfig(model_name="test-mock-model")
    )

    result = await provider.investigate(make_input())

    assert provider.provider_name == "mock"
    assert provider.model_name == "test-mock-model"
    assert result.provider_name == "mock"
    assert result.model_name == "test-mock-model"
    assert result.prompt_version == "mock-investigation-v1"


@pytest.mark.asyncio
async def test_empty_evidence_is_supported_and_reported_as_missing_information():
    provider = MockAIProvider()

    result = await provider.investigate(make_input(evidence=None))

    assert result.requires_human_review is True
    assert "No incident evidence was supplied" in result.missing_information
    assert result.confidence is not None
    assert 0.0 <= result.confidence <= 1.0


@pytest.mark.asyncio
async def test_incomplete_evidence_is_allowed_when_evidence_is_empty_dict():
    provider = MockAIProvider()

    result = await provider.investigate(make_input(evidence={}))

    assert result.missing_information
    assert result.requires_human_review is True


def test_investigation_input_accepts_empty_evidence():
    request = make_input(evidence=None)

    assert request.evidence is None
    assert request.application_name == "demo-web-app"


def test_investigation_output_rejects_invalid_confidence():
    with pytest.raises(ValidationError):
        InvestigationOutput(
            probable_root_cause="A cause",
            confidence=1.1,
            provider_name="mock",
            model_name="deterministic-mock-v1",
        )


def test_investigation_output_accepts_uncertain_result():
    result = InvestigationOutput(
        probable_root_cause="Unable to determine a definitive root cause",
        confidence=None,
        findings=[],
        recommended_actions=[],
        relevant_files=[],
        potential_risks=[],
        missing_information=["Stack trace", "Application logs"],
        requires_human_review=True,
        provider_name="mock",
        model_name="deterministic-mock-v1",
    )

    assert result.confidence is None
    assert result.missing_information == ["Stack trace", "Application logs"]


@pytest.mark.asyncio
async def test_mock_provider_explicit_unavailable_failure():
    provider = MockAIProvider(
        MockProviderConfig(failure_mode=MockFailureMode.PROVIDER_UNAVAILABLE)
    )

    with pytest.raises(AIProviderUnavailableError):
        await provider.investigate(make_input())


@pytest.mark.asyncio
async def test_mock_provider_explicit_malformed_response_failure():
    provider = MockAIProvider(
        MockProviderConfig(failure_mode=MockFailureMode.MALFORMED_RESPONSE)
    )

    with pytest.raises(AIProviderResponseError):
        await provider.investigate(make_input())


@pytest.mark.asyncio
async def test_mock_provider_returns_known_react_fixture():
    provider = MockAIProvider(
        MockProviderConfig(
            demo_output_file="demo/sample-react-app/investigation-findings.json"
        )
    )

    result = await provider.investigate(make_input(evidence={"component": "Dashboard"}))

    assert "Missing null/undefined guards" in result.probable_root_cause
    assert "extractDashboardItems(data)" in result.findings[0]
    assert result.relevant_files == [
        "src/lib/dashboard-data.mjs",
        "src/components/Dashboard.mjs",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("fixture_content", [None, "not-json", '{"confidence": 5}'])
async def test_mock_provider_fails_clearly_for_missing_or_invalid_configured_fixture(
    tmp_path, fixture_content, caplog
):
    fixture = tmp_path / "investigation.json"
    if fixture_content is not None:
        fixture.write_text(fixture_content, encoding="utf-8")
    provider = MockAIProvider(MockProviderConfig(demo_output_file=str(fixture)))

    with pytest.raises(AIProviderResponseError, match="configured AI investigation fixture"):
        await provider.investigate(make_input(evidence={"component": "Dashboard"}))

    assert "Configured AI investigation fixture could not be loaded" in caplog.text
