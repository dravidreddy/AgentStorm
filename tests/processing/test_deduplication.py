"""Unit tests for Stage 1 and Stage 2 deduplication and entity merging."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.models import Category, CollectedItem, TechnologyItem
from app.processing import deduplicate_items, normalize_title


def test_normalize_title_strips_hn_prefix_and_versions() -> None:
    assert normalize_title("Show HN: AgentStorm v1.2.0!") == "agentstorm"
    assert normalize_title("[2612.01234] Scaling MCP Agents") == "scaling mcp agents"


def test_stage1_exact_dedup_merges_github_and_hn_and_preserves_earliest_dates() -> None:
    earlier = datetime(2026, 12, 8, 6, 0, tzinfo=UTC)
    later = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)

    hn_item = CollectedItem(
        external_id="50819000",
        title="Show HN: CoolMCP",
        category=Category.DEVELOPER_TOOL,
        source_name="hackernews",
        source_url="https://news.ycombinator.com/item?id=50819000",
        canonical_url="https://github.com/Acme/CoolMCP/?utm_source=hn",
        published_at=later,
        discovered_at=later,
        source_metrics={"score": 120},
    )
    gh_item = CollectedItem(
        external_id="Acme/CoolMCP",
        title="CoolMCP",
        description="MCP gateway for agent workflows",
        category=Category.AGENT_FRAMEWORK,
        source_name="github",
        source_url="https://github.com/Acme/CoolMCP",
        canonical_url="https://github.com/Acme/CoolMCP",
        published_at=earlier,
        discovered_at=later - timedelta(hours=2),
        author="Acme",
        github_stars=350,
        tags=["mcp", "agent"],
        is_new_release=True,
    )

    result = deduplicate_items([hn_item, gh_item])
    assert result.exact_merges == 1
    assert len(result.entities) == 1

    entity = result.entities[0]
    assert entity.item.canonical_key == "github:acme/coolmcp"
    assert entity.item.published_at == earlier
    assert entity.item.first_seen_at == later - timedelta(hours=2)
    assert entity.item.description == "MCP gateway for agent workflows"
    assert entity.item.is_new_release is True
    assert len(entity.observations) == 2
    assert set(entity.item.metadata["sources"]) == {"github", "hackernews"}
    assert "https://news.ycombinator.com/item?id=50819000" in entity.source_urls
    assert "https://github.com/Acme/CoolMCP" in entity.source_urls


def test_stage2_fuzzy_dedup_merges_announcement_and_guards_distinct_repos() -> None:
    now = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)
    existing = TechnologyItem(
        canonical_key="url:https://openai.com/index/frontier-reasoning-update",
        canonical_url="https://openai.com/index/frontier-reasoning-update",
        title="Frontier Reasoning Model Release",
        category=Category.MODEL,
        first_seen_at=now - timedelta(hours=6),
        author="OpenAI",
    )

    hn_discussion = CollectedItem(
        external_id="50819999",
        title="Frontier Reasoning Model Release (OpenAI Blog)",
        category=Category.MODEL,
        source_name="hackernews",
        source_url="https://news.ycombinator.com/item?id=50819999",
        canonical_url="https://news.ycombinator.com/item?id=50819999",
        discovered_at=now,
        author="OpenAI",
        source_metrics={"score": 200},
    )

    repo_a = CollectedItem(
        external_id="org-a/awesome-mcp-server",
        title="Awesome MCP Server",
        description="Lightweight MCP server for database agents",
        category=Category.AGENT_FRAMEWORK,
        source_name="github",
        source_url="https://github.com/org-a/awesome-mcp-server",
        canonical_url="https://github.com/org-a/awesome-mcp-server",
        discovered_at=now,
    )
    repo_b = CollectedItem(
        external_id="org-b/awesome-mcp-server-pro",
        title="Awesome MCP Server",
        description="Lightweight MCP server for database agents",
        category=Category.AGENT_FRAMEWORK,
        source_name="github",
        source_url="https://github.com/org-b/awesome-mcp-server-pro",
        canonical_url="https://github.com/org-b/awesome-mcp-server-pro",
        discovered_at=now,
    )

    result = deduplicate_items([hn_discussion, repo_a, repo_b], existing_items=[existing])
    # existing + hn_discussion merged via fuzzy title; repo_a and repo_b stay distinct!
    assert result.fuzzy_merges == 1
    assert len(result.entities) == 3
    keys = {e.item.canonical_key for e in result.entities}
    assert "github:org-a/awesome-mcp-server" in keys
    assert "github:org-b/awesome-mcp-server-pro" in keys
