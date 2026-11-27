"""Provider-independent exception contract for AI investigation operations."""


class AIProviderError(Exception):
    """Base class for AI provider failures."""


class AIProviderTimeoutError(AIProviderError):
    """The provider did not complete within the configured timeout."""


class AIProviderResponseError(AIProviderError):
    """The provider returned malformed or invalid structured output."""


class AIProviderUnavailableError(AIProviderError):
    """The provider is unavailable or cannot be reached."""
