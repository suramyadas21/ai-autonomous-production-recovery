"""Factory for configured patch-generation providers."""

from shared.config import ProviderSettings

from patch_validation.patch_generation.providers.base import PatchGenerationProvider
from patch_validation.patch_generation.providers.exceptions import (
    PatchProviderUnavailableError,
)
from patch_validation.patch_generation.providers.mock import MockPatchProvider
from patch_validation.patch_generation.providers.openai import OpenAIPatchProvider


def create_patch_provider(settings: ProviderSettings) -> PatchGenerationProvider:
    provider_name = settings.provider.strip().lower()
    if provider_name == "mock":
        return MockPatchProvider()
    if provider_name == "openai":
        return OpenAIPatchProvider(
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            timeout=settings.openai_timeout,
            max_retries=settings.openai_max_retries,
        )
    raise PatchProviderUnavailableError("Configured patch provider is unsupported")
