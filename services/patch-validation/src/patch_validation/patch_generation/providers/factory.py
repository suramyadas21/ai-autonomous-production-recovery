"""Factory for configured patch-generation providers."""

from pathlib import Path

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
        # Load optional demo config from AppSettings.
        # demo_patch_fixed_file and demo_patch_target_path default to "" — demo mode
        # is inactive unless both DEMO_PATCH_FIXED_FILE and DEMO_PATCH_TARGET_PATH
        # environment variables are explicitly set.
        from shared.config import get_settings
        app_settings = get_settings()
        demo_fixed_content = ""
        demo_target_path = app_settings.demo_patch_target_path  # "" by default
        if app_settings.demo_patch_fixed_file:
            fixed_file_path = Path(app_settings.demo_patch_fixed_file)
            if fixed_file_path.exists():
                demo_fixed_content = fixed_file_path.read_text(encoding="utf-8")
        return MockPatchProvider(
            demo_fixed_content=demo_fixed_content,
            demo_target_path=demo_target_path,
        )
    if provider_name == "openai":
        return OpenAIPatchProvider(
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            timeout=settings.openai_timeout,
            max_retries=settings.openai_max_retries,
        )
    raise PatchProviderUnavailableError("Configured patch provider is unsupported")
