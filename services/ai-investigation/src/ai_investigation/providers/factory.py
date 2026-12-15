"""Provider factory for AI incident investigation."""

from ai_investigation.providers.base import AIInvestigationProvider
from ai_investigation.providers.mock import MockAIProvider, MockProviderConfig
from ai_investigation.providers.openai import OpenAIProvider
from shared.config import ProviderSettings


def create_investigation_provider(settings: ProviderSettings) -> AIInvestigationProvider:
    """Create the configured provider without embedding credentials in source."""

    provider_name = settings.provider.strip().lower()

    if provider_name == "mock":
        # Load optional demo output file from AppSettings.
        # demo_investigation_output_file defaults to "" — no demo file is loaded unless
        # the DEMO_INVESTIGATION_OUTPUT_FILE environment variable is explicitly set.
        from shared.config import get_settings
        app_settings = get_settings()
        demo_output_file = app_settings.demo_investigation_output_file  # "" by default
        config = MockProviderConfig(demo_output_file=demo_output_file)
        return MockAIProvider(config=config)

    if provider_name == "openai":
        return OpenAIProvider(
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            timeout=settings.openai_timeout,
            max_retries=settings.openai_max_retries,
        )

    raise ValueError(f"Unsupported AI provider: {provider_name}")
