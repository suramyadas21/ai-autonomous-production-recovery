"""OpenAI adapter for the provider-independent investigation interface."""

from __future__ import annotations

import json
from typing import Any, Protocol

from pydantic import ValidationError

from ai_investigation.evidence import sanitize_investigation_input
from ai_investigation.providers.base import AIInvestigationProvider
from ai_investigation.providers.exceptions import (
    AIProviderResponseError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
)
from ai_investigation.schemas import InvestigationInput, InvestigationOutput


class _AsyncChatCompletions(Protocol):
    async def create(self, **kwargs: Any) -> Any:
        """Create a chat completion."""


class _AsyncChat(Protocol):
    completions: _AsyncChatCompletions


class _AsyncOpenAIClient(Protocol):
    chat: _AsyncChat


_INVESTIGATION_PROMPT_VERSION = "openai-investigation-v1"


class OpenAIProvider(AIInvestigationProvider):
    """Investigation provider backed by the OpenAI Async client.

    Credentials are supplied by environment-backed ProviderSettings. This class
    does not read credentials from requests, prompts, or provider responses.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4",
        timeout: int = 30,
        max_retries: int = 3,
        client: _AsyncOpenAIClient | None = None,
    ) -> None:
        if not api_key:
            raise AIProviderUnavailableError("OpenAI credentials are not configured")

        self._model = model
        self.last_sanitized_request: InvestigationInput | None = None
        if client is not None:
            self._client = client
        else:
            try:
                from openai import AsyncOpenAI

                self._client = AsyncOpenAI(
                    api_key=api_key,
                    timeout=timeout,
                    max_retries=max_retries,
                )
            except Exception as exc:
                raise AIProviderUnavailableError(
                    "The OpenAI provider could not be initialized"
                ) from exc

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return self._model

    async def investigate(self, request: InvestigationInput) -> InvestigationOutput:
        sanitized_request = sanitize_investigation_input(request)
        self.last_sanitized_request = sanitized_request
        prompt = self._build_prompt(sanitized_request)

        try:
            completion = await self._client.chat.completions.create(
                model=self._model,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You produce structured incident investigation findings. "
                            "Use only supplied evidence. If evidence is incomplete, "
                            "state uncertainty and missing information. Never approve "
                            "patches or claim that execution is authorized."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
            )
        except TimeoutError as exc:
            raise AIProviderTimeoutError("The OpenAI provider timed out") from exc
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code in {408, 429, 500, 502, 503, 504}:
                raise AIProviderUnavailableError(
                    "The OpenAI provider is temporarily unavailable"
                ) from exc
            raise AIProviderUnavailableError(
                "The OpenAI provider request failed"
            ) from exc

        try:
            content = completion.choices[0].message.content
            if not isinstance(content, str) or not content.strip():
                raise AIProviderResponseError("The OpenAI response was empty")

            payload = json.loads(content)
            if not isinstance(payload, dict):
                raise AIProviderResponseError(
                    "The OpenAI response was not a JSON object"
                )

            payload["provider_name"] = self.provider_name
            payload["model_name"] = self.model_name
            payload.setdefault("prompt_version", _INVESTIGATION_PROMPT_VERSION)
            return InvestigationOutput.model_validate(payload)
        except AIProviderResponseError:
            raise
        except (json.JSONDecodeError, ValidationError, AttributeError, IndexError, KeyError):
            raise AIProviderResponseError(
                "The OpenAI response did not match the investigation schema"
            )

    @staticmethod
    def _build_prompt(request: InvestigationInput) -> str:
        payload = request.model_dump(mode="json", exclude={"correlation_id"})
        return json.dumps(
            {
                "task": "investigate_incident",
                "incident": payload,
                "required_output": {
                    "probable_root_cause": "string",
                    "confidence": "number from 0.0 to 1.0 or null",
                    "findings": "array of strings",
                    "recommended_actions": "array of strings",
                    "relevant_files": "array of strings",
                    "potential_risks": "array of strings",
                    "missing_information": "array of strings",
                    "requires_human_review": "boolean",
                },
            },
            ensure_ascii=False,
        )
