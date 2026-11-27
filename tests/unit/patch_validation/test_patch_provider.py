"""Unit tests for patch provider abstraction and OpenAI adapter."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from patch_validation.patch_generation.providers.exceptions import (
    PatchProviderResponseError,
    PatchProviderTimeoutError,
)
from patch_validation.patch_generation.providers.factory import create_patch_provider
from patch_validation.patch_generation.providers.mock import MockPatchProvider
from patch_validation.patch_generation.providers.openai import OpenAIPatchProvider
from patch_validation.patch_generation.schemas import PatchGenerationRequest
from shared.config import ProviderSettings


class FakeCompletions:
    def __init__(self, content=None, error=None):
        self.content = content
        self.error = error
        self.request = None

    async def create(self, **kwargs):
        self.request = kwargs
        if self.error:
            raise self.error
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=self.content),
                )
            ]
        )


class FakeClient:
    def __init__(self, content=None, error=None):
        self.completions = FakeCompletions(content, error)
        self.chat = SimpleNamespace(completions=self.completions)


def make_request() -> PatchGenerationRequest:
    return PatchGenerationRequest.model_validate(
        {
            "investigation_id": "9a000000-0000-4000-8000-000000000002",
            "source_revision": "revision-1",
            "source_context_reference": "snapshot-1",
            "investigation_findings": {
                "probable_root_cause": "Missing empty-state handling",
                "findings": ["Renderer assumes at least one item"],
                "recommended_actions": ["Handle empty collections"],
                "relevant_files": ["src/app.py"],
                "confidence": 0.7,
                "potential_risks": [],
                "missing_information": [],
            },
            "source_context": [
                {"path": "src/app.py", "content": "def render(items):\n    return items[0]\n"}
            ],
        }
    )


def output_json(source_revision: str = "revision-1") -> str:
    return json.dumps(
        {
            "description": "Add empty-state handling",
            "patch_diff": (
                "diff --git a/src/app.py b/src/app.py\n"
                "--- a/src/app.py\n"
                "+++ b/src/app.py\n"
                "@@ -1 +1,2 @@\n"
                "-old\n"
                "+new\n"
                "+return None\n"
            ),
            "source_revision": source_revision,
            "risk_level": "LOW",
        }
    )


@pytest.mark.asyncio
async def test_openai_patch_provider_requests_structured_suggestion():
    fake_client = FakeClient(content=output_json())
    provider = OpenAIPatchProvider(
        api_key="test-only-key",
        model="test-model",
        timeout=9,
        max_retries=1,
        client=fake_client,
    )

    result = await provider.generate_patch(make_request())

    assert result.description == "Add empty-state handling"
    assert result.source_revision == "revision-1"
    assert provider.provider_name == "openai"
    assert provider.model_name == "test-model"
    assert provider.prompt_version == "openai-patch-generation-v1"
    messages = fake_client.completions.request["messages"]
    assert "Never approve, execute, or apply a patch" in messages[0]["content"]
    assert "src/app.py" in messages[1]["content"]


@pytest.mark.asyncio
async def test_openai_patch_provider_rejects_incomplete_structured_output():
    provider = OpenAIPatchProvider(
        api_key="test-only-key",
        model="test-model",
        client=FakeClient(content='{"patch_diff":"incomplete"}'),
    )

    with pytest.raises(PatchProviderResponseError):
        await provider.generate_patch(make_request())


@pytest.mark.asyncio
async def test_openai_patch_provider_maps_timeout_without_exposing_exception():
    provider = OpenAIPatchProvider(
        api_key="test-only-key",
        model="test-model",
        client=FakeClient(error=TimeoutError("api_key=synthetic-secret")),
    )

    with pytest.raises(PatchProviderTimeoutError) as error:
        await provider.generate_patch(make_request())
    assert "synthetic-secret" not in str(error.value)


def test_provider_factory_uses_configured_mock_or_openai_adapter():
    mock = create_patch_provider(ProviderSettings(provider="mock"))
    openai = create_patch_provider(
        ProviderSettings(
            provider="openai",
            openai_api_key="test-only-key",
            openai_model="configured-model",
        )
    )
    assert isinstance(mock, MockPatchProvider)
    assert isinstance(openai, OpenAIPatchProvider)
    assert openai.model_name == "configured-model"
