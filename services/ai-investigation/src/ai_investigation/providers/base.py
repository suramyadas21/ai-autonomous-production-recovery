"""Provider-independent abstract interface for AI incident investigation."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ai_investigation.schemas import InvestigationInput, InvestigationOutput


class AIInvestigationProvider(ABC):
    """Common interface for all investigation providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Stable provider identifier used in persistence and audit metadata."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Stable model identifier used in persistence and audit metadata."""

    @abstractmethod
    async def investigate(self, request: InvestigationInput) -> InvestigationOutput:
        """Return validated structured investigation findings."""
