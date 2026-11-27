"""Provider factory for AI incident investigation."""

from ai_investigation.providers.base import AIInvestigationProvider
from ai_investigation.providers.mock import MockAIProvider
from ai_investigation.providers.openai import OpenAIProvider
from shared.config import ProviderSettings


def create_investigation_provider(settings: ProviderSettings) -> AIInvestigationProvider:
    """Create the configured provider without embedding credentials in source."""

    provider_name = settings.provider.strip().lower()

    if provider_name == "mock":
        return MockAIProvider()

    if provider_name == "openai":
        return OpenAIProvider(
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            timeout=settings.openai_timeout,
            max_retries=settings.openai_max_retries,
        )

    raise ValueError(f"Unsupported AI provider: {provider_name}")
