"""Provider-independent patch-generation interface."""

from __future__ import annotations

from abc import ABC, abstractmethod

from patch_validation.patch_generation.schemas import (
    PatchGenerationOutput,
    PatchGenerationRequest,
)


class PatchGenerationProvider(ABC):
    @property
    @abstractmethod
    def provider_name(self) -> str: ...

    @property
    @abstractmethod
    def model_name(self) -> str: ...

    @property
    @abstractmethod
    def prompt_version(self) -> str: ...

    @abstractmethod
    async def generate_patch(
        self, request: PatchGenerationRequest
    ) -> PatchGenerationOutput: ...
