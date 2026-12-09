"""Unit tests for deterministic categorization and development type classification."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.models import Category, TechnologyItem
from app.processing import (
    DevelopmentType,
    assign_category,
    classify_development_type,
    enrich_item_classification,
)


def test_assign_category_detects_domain_accurately() -> None:
    now = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)
    infra = TechnologyItem(
        canonical_key="github:acme/fast-vllm",
        title="Fast Inference Serving Engine",
        description="FP8 quantization and vLLM compatible serving runtime",
        category=Category.OPEN_SOURCE,
        first_seen_at=now,
        tags=["llm", "gpu"],
    )
    assert assign_category(infra) == Category.INFRASTRUCTURE

    agent = TechnologyItem(
        canonical_key="github:acme/mcp-swarm",
        title="Multi-Agent MCP Orchestrator",
        description="A2A and MCP tool calling framework",
        category=Category.OPEN_SOURCE,
        first_seen_at=now,
    )
    assert assign_category(agent) == Category.AGENT_FRAMEWORK


def test_old_repo_not_classified_as_new_release() -> None:
    now = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)
    old_repo = TechnologyItem(
        canonical_key="github:acme/legacy-rag",
        title="Legacy RAG Toolkit",
        category=Category.AGENT_FRAMEWORK,
        first_seen_at=now,
        published_at=now - timedelta(days=365),
        is_new_release=True,  # noisy flag should be overridden by published_at age
        is_major_update=False,
    )
    assert classify_development_type(old_repo, stars_delta=120, now=now) == (
        DevelopmentType.GAINING_TRACTION
    )
    assert classify_development_type(old_repo, stars_delta=None, now=now) == (
        DevelopmentType.ECOSYSTEM_IMPROVEMENT
    )


def test_enrich_item_classification_sets_metadata_development_type() -> None:
    now = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)
    fresh = TechnologyItem(
        canonical_key="github:acme/new-cli",
        title="Agent CLI Debugger",
        description="Interactive CLI debugger for coding assistant workflows",
        category=Category.OPEN_SOURCE,
        first_seen_at=now,
        published_at=now - timedelta(hours=12),
        is_new_release=True,
    )
    enriched = enrich_item_classification(fresh, now=now)
    assert enriched.category == Category.DEVELOPER_TOOL
    assert enriched.metadata["development_type"] == DevelopmentType.NEW_RELEASE.value
