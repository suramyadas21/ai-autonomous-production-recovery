"""Unit tests for the OpenAI investigation adapter and provider factory."""

import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from ai_investigation.providers.factory import create_investigation_provider
from ai_investigation.providers.mock import MockAIProvider
from ai_investigation.providers.openai import OpenAIProvider
from ai_investigation.providers.exceptions import (
    AIProviderResponseError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
)
from ai_investigation.schemas import InvestigationInput
from shared.config import ProviderSettings


def make_input() -> InvestigationInput:
    return InvestigationInput(
        incident_id="9a000000-0000-4000-8000-000000000001",
        application_name="demo-web-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Application failed to render",
        source="frontend",
        evidence={"route": "/dashboard"},
        source_revision="test-revision",
    )


class FakeCompletions:
    def __init__(self, content=None, error=None):
        self.content = content
        self.error = error

    async def create(self, **kwargs):
        if self.error:
            raise self.error
        message = SimpleNamespace(content=self.content)
        choice = SimpleNamespace(message=message)
        return SimpleNamespace(choices=[choice])


class FakeClient:
    def __init__(self, content=None, error=None):
        completions = FakeCompletions(content=content, error=error)
        self.chat = SimpleNamespace(completions=completions)


def valid_json_content() -> str:
    return """{
      "probable_root_cause": "Dashboard data was not handled",
      "confidence": 0.75,
      "findings": ["The component assumes data is present"],
      "recommended_actions": ["Add empty-data handling"],
      "relevant_files": ["src/components/Dashboard.tsx"],
      "potential_risks": ["Affects rendering behavior"],
      "missing_information": [],
      "requires_human_review": true
    }"""


@pytest.mark.asyncio
async def test_openai_provider_parses_and_validates_structured_response():
    provider = OpenAIProvider(
        api_key="test-only-key",
        model="test-model",
        timeout=12,
        max_retries=1,
        client=FakeClient(content=valid_json_content()),
    )

    result = await provider.investigate(make_input())

    assert result.provider_name == "openai"
    assert result.model_name == "test-model"
    assert result.prompt_version == "openai-investigation-v1"
    assert result.probable_root_cause == "Dashboard data was not handled"


@pytest.mark.asyncio
async def test_openai_provider_rejects_malformed_json():
    provider = OpenAIProvider(
        api_key="test-only-key",
        client=FakeClient(content="not-json"),
    )

    with pytest.raises(AIProviderResponseError):
        await provider.investigate(make_input())


@pytest.mark.asyncio
async def test_openai_provider_rejects_invalid_output_schema():
    provider = OpenAIProvider(
        api_key="test-only-key",
        client=FakeClient(content='{"confidence": 2.0}'),
    )

    with pytest.raises(AIProviderResponseError):
        await provider.investigate(make_input())


@pytest.mark.parametrize(
    "field",
    [
        "probable_root_cause",
        "findings",
        "recommended_actions",
        "relevant_files",
        "confidence",
        "potential_risks",
        "missing_information",
    ],
)
@pytest.mark.asyncio
async def test_openai_provider_rejects_each_omitted_ac3_field(field: str):
    payload = json.loads(valid_json_content())
    del payload[field]
    provider = OpenAIProvider(
        api_key="test-only-key",
        client=FakeClient(content=json.dumps(payload)),
    )

    with pytest.raises(AIProviderResponseError):
        await provider.investigate(make_input())


@pytest.mark.asyncio
async def test_openai_provider_accepts_explicit_null_confidence():
    payload = json.loads(valid_json_content())
    payload["confidence"] = None
    provider = OpenAIProvider(
        api_key="test-only-key",
        client=FakeClient(content=json.dumps(payload)),
    )

    result = await provider.investigate(make_input())

    assert result.confidence is None


@pytest.mark.asyncio
async def test_openai_provider_maps_timeout_error():
    provider = OpenAIProvider(
        api_key="test-only-key",
        client=FakeClient(error=TimeoutError()),
    )

    with pytest.raises(AIProviderTimeoutError):
        await provider.investigate(make_input())


@pytest.mark.asyncio
async def test_openai_provider_maps_unavailable_error():
    error = RuntimeError("provider-side-secret")
    provider = OpenAIProvider(
        api_key="test-only-key",
        client=FakeClient(error=error),
    )

    with pytest.raises(AIProviderUnavailableError) as exc:
        await provider.investigate(make_input())

    assert "provider-side-secret" not in str(exc.value)


def test_openai_provider_requires_environment_supplied_key():
    with pytest.raises(AIProviderUnavailableError):
        OpenAIProvider(api_key="")


def test_factory_selects_mock_provider():
    provider = create_investigation_provider(ProviderSettings(provider="mock"))

    assert isinstance(provider, MockAIProvider)


def test_factory_selects_openai_provider():
    provider = create_investigation_provider(
        ProviderSettings(
            provider="openai",
            openai_api_key="test-only-key",
            openai_model="test-model",
            openai_timeout=11,
            openai_max_retries=2,
        )
    )

    assert isinstance(provider, OpenAIProvider)
    assert provider.provider_name == "openai"
    assert provider.model_name == "test-model"


def test_factory_rejects_unknown_provider():
    with pytest.raises(ValueError, match="Unsupported AI provider"):
        create_investigation_provider(ProviderSettings(provider="unknown"))
