"""Google Gemini LLM provider implementation using google-genai SDK."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

from app.providers.base import BaseLLMProvider, LLMCallResult, LLMProviderError, T

logger = logging.getLogger(__name__)

_RETRYABLE_API_CODES = frozenset({429, 500, 502, 503, 504})


class _TransientGeminiError(RuntimeError):
    """Internal wrapper marking transient Gemini SDK failures eligible for retry."""


def _is_retryable(exc: BaseException) -> bool:
    return isinstance(
        exc,
        (_TransientGeminiError, httpx.TimeoutException, httpx.TransportError, TimeoutError),
    )


class GeminiProvider(BaseLLMProvider):
    """Structured async Gemini provider backed by google-genai."""

    provider_name = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "gemini-3.5-flash-lite",
        max_retries: int = 2,
        thinking_budget: int = 0,
        client: Any | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        if client is None and (not api_key or not api_key.strip()):
            raise ValueError("GeminiProvider requires a non-empty api_key.")
        self._api_key = api_key.strip() if api_key else ""
        self.model_name = model_name.strip() or "gemini-3.5-flash-lite"
        self._max_retries = max(0, max_retries)
        self._thinking_budget = max(0, thinking_budget)
        self._client = (
            client
            if client is not None
            else genai.Client(
                api_key=self._api_key,
                http_options=types.HttpOptions(
                    timeout=30000,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
        )
        self._sleep_fn = sleep_fn

    def _scrub_error(self, message: str) -> str:
        if self._api_key:
            return message.replace(self._api_key, "***")
        return message

    async def generate(
        self,
        prompt: str,
        response_schema: type[T],
        *,
        system_instruction: str | None = None,
        temperature: float = 0.2,
    ) -> LLMCallResult[T]:
        config_kwargs: dict[str, Any] = {
            "response_mime_type": "application/json",
            "response_schema": response_schema,
            "temperature": temperature,
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        if "2.5" in self.model_name:
            config_kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_budget=self._thinking_budget
            )

        config = types.GenerateContentConfig(**config_kwargs)

        retrying_kwargs: dict[str, Any] = {
            "stop": stop_after_attempt(self._max_retries + 1),
            "retry": retry_if_exception(_is_retryable),
            "wait": wait_exponential(multiplier=1, min=1, max=10),
            "reraise": True,
        }
        if self._sleep_fn is not None:
            retrying_kwargs["sleep"] = self._sleep_fn

        started = time.monotonic()
        try:
            async for attempt in AsyncRetrying(**retrying_kwargs):
                with attempt:
                    try:
                        response = await self._client.aio.models.generate_content(
                            model=self.model_name,
                            contents=prompt,
                            config=config,
                        )
                    except genai_errors.APIError as exc:
                        status_code = getattr(exc, "code", None)
                        msg = self._scrub_error(str(exc))
                        if status_code in _RETRYABLE_API_CODES:
                            logger.warning(
                                "Transient Gemini APIError (%s) on attempt %d: %s",
                                status_code,
                                attempt.retry_state.attempt_number,
                                msg,
                            )
                            raise _TransientGeminiError(
                                f"Transient Gemini error {status_code}: {msg}"
                            ) from exc
                        raise LLMProviderError(
                            f"Gemini API error ({status_code}): {msg}"
                        ) from exc
                    except (TimeoutError, httpx.TimeoutException, httpx.TransportError) as exc:
                        raise _TransientGeminiError(f"Network error: {exc}") from exc

                    raw_text = getattr(response, "text", None) or ""
                    parsed_obj = getattr(response, "parsed", None)

                    try:
                        if parsed_obj is not None:
                            validated = response_schema.model_validate(parsed_obj)
                        elif raw_text.strip():
                            validated = response_schema.model_validate_json(raw_text)
                        else:
                            raise _TransientGeminiError("Gemini returned an empty response body.")
                    except ValidationError as exc:
                        raise _TransientGeminiError(
                            f"Structured output validation failed: {exc}"
                        ) from exc

                    usage = getattr(response, "usage_metadata", None)
                    input_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
                    output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
                    thoughts_tokens = int(getattr(usage, "thoughts_token_count", 0) or 0)
                    # Thinking tokens are billed at the output rate
                    billed_output_tokens = output_tokens + thoughts_tokens

                    duration_ms = int((time.monotonic() - started) * 1000)
                    return LLMCallResult(
                        parsed=validated,
                        raw_text=raw_text,
                        provider=self.provider_name,
                        model_name=self.model_name,
                        input_tokens=input_tokens,
                        output_tokens=billed_output_tokens,
                        duration_ms=duration_ms,
                    )
        except LLMProviderError:
            raise
        except Exception as exc:
            raise LLMProviderError(self._scrub_error(f"{type(exc).__name__}: {exc}")) from exc

        raise LLMProviderError("Gemini generation exited retry loop unexpectedly.")
