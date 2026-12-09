"""Abstract LLM provider contract and structured generation response."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMProviderError(RuntimeError):
    """Raised when an LLM request fails or returns unparseable output."""


@dataclass(frozen=True)
class LLMCallResult[ModelT: BaseModel]:
    """Structured output and token telemetry from a single LLM invocation."""

    parsed: ModelT | None
    raw_text: str
    provider: str
    model_name: str
    input_tokens: int
    output_tokens: int
    duration_ms: int


class BaseLLMProvider(ABC):
    """Provider abstraction allowing additional LLM backends without pipeline changes."""

    provider_name: str
    model_name: str

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        response_schema: type[T],
        *,
        system_instruction: str | None = None,
        temperature: float = 0.2,
    ) -> LLMCallResult[T]:
        """Execute a structured generation call returning a validated Pydantic model."""
