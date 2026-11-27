"""Safe provider failure types used by Patch and Validation Service."""


class PatchProviderError(Exception):
    """Base class for provider failures; messages are never returned to callers."""


class PatchProviderTimeoutError(PatchProviderError):
    """Provider request exceeded its configured timeout."""


class PatchProviderUnavailableError(PatchProviderError):
    """Provider could not complete the generation request."""


class PatchProviderResponseError(PatchProviderError):
    """Provider output was malformed or incomplete."""
