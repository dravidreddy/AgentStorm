"""Deterministic technology categorization and development lifecycle classification."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from enum import StrEnum

from app.models.technology import Category, TechnologyItem, ensure_utc, utc_now


class DevelopmentType(StrEnum):
    """Distinguishes truly new releases from updates and resurgent repositories."""

    NEW_RELEASE = "new_release"
    MAJOR_UPDATE = "major_update"
    GAINING_TRACTION = "gaining_traction"
    RESEARCH_DEVELOPMENT = "research_development"
    ECOSYSTEM_IMPROVEMENT = "ecosystem_improvement"


_CATEGORY_KEYWORDS: dict[Category, tuple[str, ...]] = {
    Category.AGENT_FRAMEWORK: (
        "mcp",
        "model context protocol",
        "a2a",
        "agent",
        "agentic",
        "multi-agent",
        "tool calling",
        "langgraph",
        "orchestration",
    ),
    Category.INFRASTRUCTURE: (
        "vllm",
        "sglang",
        "inference",
        "quantization",
        "serving",
        "cuda",
        "tensorrt",
        "gguf",
        "runtime",
        "deployment",
        "gpu",
    ),
    Category.MODEL: (
        "llm",
        "language model",
        "multimodal",
        "weights",
        "checkpoint",
        "reasoning model",
        "text-generation",
        "vision-language",
        "foundation model",
    ),
    Category.DEVELOPER_TOOL: (
        "cli",
        "sdk",
        "ide",
        "copilot",
        "coding assistant",
        "devtools",
        "developer tool",
        "code review",
        "debugger",
        "testing",
    ),
    Category.RESEARCH: (
        "arxiv",
        "paper",
        "benchmark",
        "evaluation",
        "eval",
        "dataset",
        "ablation",
        "preprint",
        "rag",
    ),
    Category.OPEN_SOURCE: (
        "open source",
        "open-source",
        "library",
        "repository",
        "framework",
    ),
}

_COMPILED_PATTERNS: dict[Category, list[re.Pattern[str]]] = {
    category: [
        re.compile(
            rf"\b{re.escape(kw)}\b" if len(kw) <= 5 and " " not in kw else re.escape(kw),
            re.IGNORECASE,
        )
        for kw in keywords
    ]
    for category, keywords in _CATEGORY_KEYWORDS.items()
}


def assign_category(
    item: TechnologyItem,
    *,
    source_names: Sequence[str] = (),
) -> Category:
    """Assign a normalized category from canonical key, tags, title, and description."""
    if item.canonical_key.startswith("arxiv:") or "arxiv" in source_names:
        return Category.RESEARCH
    if item.canonical_key.startswith("huggingface:model:"):
        return Category.MODEL
    if item.canonical_key.startswith("huggingface:dataset:"):
        return Category.RESEARCH

    weighted_text_parts = [
        (item.title, 2),
        (" ".join(item.tags), 2),
        (item.description or "", 1),
    ]

    scores: dict[Category, int] = dict.fromkeys(Category, 0)
    for category, patterns in _COMPILED_PATTERNS.items():
        for text, weight in weighted_text_parts:
            if not text:
                continue
            for pattern in patterns:
                if pattern.search(text):
                    scores[category] += weight

    best_category = item.category
    best_score = 0
    for category, score in scores.items():
        if score > best_score:
            best_score = score
            best_category = category

    return best_category if best_score > 0 else item.category


def classify_development_type(
    item: TechnologyItem,
    *,
    stars_delta: int | None = None,
    downloads_delta: int | None = None,
    now: datetime | None = None,
    new_release_window_days: int = 14,
) -> DevelopmentType:
    """Classify whether an item is truly new, updated, gaining traction, or research."""
    reference_now = ensure_utc(now) or utc_now()
    published = ensure_utc(item.published_at)

    age_days: float | None = None
    if published is not None:
        age_days = max(0.0, (reference_now - published).total_seconds() / 86400.0)

    # An older technology gaining attention today must not be misclassified as a new release
    if item.is_new_release and (age_days is None or age_days <= new_release_window_days):
        if item.category == Category.RESEARCH:
            return DevelopmentType.RESEARCH_DEVELOPMENT
        return DevelopmentType.NEW_RELEASE

    if item.is_major_update:
        return DevelopmentType.MAJOR_UPDATE

    if (stars_delta is not None and stars_delta > 0) or (
        downloads_delta is not None and downloads_delta > 0
    ):
        return DevelopmentType.GAINING_TRACTION

    if item.category == Category.RESEARCH:
        return DevelopmentType.RESEARCH_DEVELOPMENT

    return DevelopmentType.ECOSYSTEM_IMPROVEMENT


def enrich_item_classification(
    item: TechnologyItem,
    *,
    source_names: Sequence[str] = (),
    stars_delta: int | None = None,
    downloads_delta: int | None = None,
    now: datetime | None = None,
) -> TechnologyItem:
    """Return an updated TechnologyItem with refined category and development_type."""
    category = assign_category(item, source_names=source_names)
    updated_item = item.model_copy(update={"category": category})
    dev_type = classify_development_type(
        updated_item,
        stars_delta=stars_delta,
        downloads_delta=downloads_delta,
        now=now or datetime.now(UTC),
    )
    return updated_item.model_copy(
        update={
            "metadata": {
                **updated_item.metadata,
                "development_type": dev_type.value,
            }
        }
    )
