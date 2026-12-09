"""LLM token usage accounting, pricing estimation, and daily budget enforcement."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal

from app.models.briefing import LLMUsageRecord

logger = logging.getLogger(__name__)

_MILLION = Decimal("1000000")


@dataclass(frozen=True)
class ModelPricing:
    """USD cost per 1M input and output tokens."""

    input_per_million_usd: Decimal
    output_per_million_usd: Decimal


# Published per-million token rates (USD). Matched by model prefix when exact key absent.
_MODEL_PRICING: dict[str, ModelPricing] = {
    "gemini-3.5-flash-lite": ModelPricing(Decimal("0.30"), Decimal("2.50")),
    "gemini-3.5-flash": ModelPricing(Decimal("1.50"), Decimal("9.00")),
    "gemini-3.1-flash-lite": ModelPricing(Decimal("0.10"), Decimal("0.40")),
    "gemini-2.5-flash": ModelPricing(Decimal("0.30"), Decimal("2.50")),
    "gemini-2.5-flash-lite": ModelPricing(Decimal("0.10"), Decimal("0.40")),
    "gemini-2.5-pro": ModelPricing(Decimal("1.25"), Decimal("10.00")),
    "gemini-2.0-flash": ModelPricing(Decimal("0.10"), Decimal("0.40")),
    "gemini-2.0-flash-lite": ModelPricing(Decimal("0.075"), Decimal("0.30")),
}

_DEFAULT_PRICING = ModelPricing(Decimal("0.30"), Decimal("2.50"))


class BudgetExhaustedError(RuntimeError):
    """Raised before making an LLM call that would exceed the configured daily budget."""


def estimate_call_cost_usd(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
) -> Decimal:
    """Compute estimated USD cost for a single LLM call."""
    normalized = model_name.strip().lower()
    pricing = _MODEL_PRICING.get(normalized)
    if pricing is None:
        for prefix, candidate in sorted(
            _MODEL_PRICING.items(),
            key=lambda kv: len(kv[0]),
            reverse=True,
        ):
            if normalized.startswith(prefix):
                pricing = candidate
                break
    if pricing is None:
        pricing = _DEFAULT_PRICING

    input_cost = (Decimal(max(0, input_tokens)) / _MILLION) * pricing.input_per_million_usd
    output_cost = (Decimal(max(0, output_tokens)) / _MILLION) * pricing.output_per_million_usd
    return (input_cost + output_cost).quantize(Decimal("0.000001"))


class CostTracker:
    """Tracks token consumption and enforces max_daily_cost_usd across a pipeline run."""

    def __init__(
        self,
        *,
        max_daily_cost_usd: float | Decimal,
        execution_id: str | None = None,
    ) -> None:
        self.max_daily_cost_usd = Decimal(str(max_daily_cost_usd))
        self.execution_id = execution_id
        self.records: list[LLMUsageRecord] = []
        self.total_cost_usd = Decimal("0.000000")
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    @property
    def remaining_budget_usd(self) -> Decimal:
        remaining = self.max_daily_cost_usd - self.total_cost_usd
        return max(Decimal("0.000000"), remaining)

    @property
    def is_budget_exhausted(self) -> bool:
        return self.total_cost_usd >= self.max_daily_cost_usd

    def check_budget(self, *, estimated_min_reserve_usd: Decimal = Decimal("0.000500")) -> None:
        """Raise BudgetExhaustedError if remaining budget cannot safely cover another call."""
        if self.total_cost_usd + estimated_min_reserve_usd > self.max_daily_cost_usd:
            raise BudgetExhaustedError(
                f"Daily LLM budget exhausted (${self.total_cost_usd:.6f} / "
                f"${self.max_daily_cost_usd:.2f})"
            )

    def record_success(
        self,
        *,
        stage: str,
        provider: str,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        duration_ms: int,
    ) -> LLMUsageRecord:
        """Record a completed LLM call and accumulate cost/token totals."""
        cost = estimate_call_cost_usd(model_name, input_tokens, output_tokens)
        self.total_cost_usd += cost
        self.total_input_tokens += max(0, input_tokens)
        self.total_output_tokens += max(0, output_tokens)

        record = LLMUsageRecord(
            execution_id=self.execution_id,
            stage=stage,
            provider=provider,
            model_name=model_name,
            input_tokens=max(0, input_tokens),
            output_tokens=max(0, output_tokens),
            estimated_cost_usd=cost,
            duration_ms=max(0, duration_ms),
            status="success",
        )
        self.records.append(record)
        return record

    def record_failure(
        self,
        *,
        stage: str,
        provider: str,
        model_name: str,
        duration_ms: int,
        error_message: str,
    ) -> LLMUsageRecord:
        """Record a failed or budget-blocked LLM call for observability."""
        record = LLMUsageRecord(
            execution_id=self.execution_id,
            stage=stage,
            provider=provider,
            model_name=model_name,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd=Decimal("0.000000"),
            duration_ms=max(0, duration_ms),
            status="failed",
            error_message=error_message[:500],
        )
        self.records.append(record)
        return record
