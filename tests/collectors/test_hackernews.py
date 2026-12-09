"""Unit tests for HackerNewsCollector."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx

from app.collectors.hackernews import HackerNewsCollector
from app.config.loader import HackerNewsSourceConfig
from app.models import Category


async def test_hackernews_collector_filters_relevance_and_handles_missing_urls() -> None:
    since = datetime(2026, 12, 8, 0, 0, tzinfo=UTC)
    recent_ts = int(datetime(2026, 12, 9, 5, 0, tzinfo=UTC).timestamp())
    old_ts = int(datetime(2026, 12, 1, 0, 0, tzinfo=UTC).timestamp())

    stories = {
        101: {
            "id": 101,
            "type": "story",
            "by": "alice",
            "time": recent_ts,
            "title": "Show HN: Open-source MCP server for local AI agents",
            "url": "https://github.com/acme/mcp-server",
            "score": 95,
            "descendants": 32,
        },
        102: {
            "id": 102,
            "type": "story",
            "by": "bob",
            "time": recent_ts,
            "title": "Traditional painting restoration techniques",
            "url": "https://example.com/painting",
            "score": 250,
            "descendants": 40,
        },
        103: {
            "id": 103,
            "type": "story",
            "by": "carol",
            "time": recent_ts,
            "title": "Ask HN: Best open-weight LLM inference stack?",
            "text": "Comparing vLLM and SGLang",
            "score": 45,
            "descendants": 18,
        },
        104: {
            "id": 104,
            "type": "story",
            "by": "dave",
            "time": old_ts,
            "title": "Old AI paper",
            "score": 100,
        },
        105: {
            "id": 105,
            "type": "story",
            "deleted": True,
            "time": recent_ts,
            "title": "Deleted LLM post",
            "score": 50,
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v0/topstories.json":
            return httpx.Response(200, json=[101, 102, 103, 104, 105])
        if request.url.path.startswith("/v0/item/"):
            item_id = int(request.url.path.rsplit("/", 1)[-1].removesuffix(".json"))
            return httpx.Response(200, json=stories.get(item_id))
        return httpx.Response(404)

    config = HackerNewsSourceConfig(
        story_feeds=["topstories"],
        max_items_per_feed=10,
        min_score=10,
        keywords=["ai", "llm", "mcp", "agent"],
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        collector = HackerNewsCollector(config, client=client)
        items = await collector.fetch(since)

    assert len(items) == 2
    by_id = {item.external_id: item for item in items}

    assert "102" not in by_id  # "painting" must not match "ai"
    assert str(by_id["101"].canonical_url) == "https://github.com/acme/mcp-server"
    assert str(by_id["101"].source_url) == "https://news.ycombinator.com/item?id=101"
    assert by_id["101"].is_new_release is True
    assert by_id["101"].category == Category.AGENT_FRAMEWORK

    assert str(by_id["103"].canonical_url) == "https://news.ycombinator.com/item?id=103"
    assert by_id["103"].category == Category.INFRASTRUCTURE
