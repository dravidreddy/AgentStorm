"""Live external API smoke tests for Milestone 2 collectors."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.collectors import (
    ArxivCollector,
    GitHubCollector,
    HackerNewsCollector,
    HuggingFaceCollector,
    RSSCollector,
    collect_all_sources,
)
from app.config import Settings, load_app_config


@pytest.mark.integration
async def test_live_collectors_smoke() -> None:
    settings = Settings()
    config = load_app_config(settings)
    since = datetime.now(UTC) - timedelta(days=3)

    # Keep live smoke test lightweight so it runs fast without wasting API quotas
    gh_cfg = config.sources.github.model_copy(
        update={"topics": ["mcp"], "per_page": 5, "max_pages": 1, "max_release_lookups": 2}
    )
    hf_cfg = config.sources.huggingface.model_copy(
        update={"models_limit": 5, "datasets_limit": 3, "spaces_limit": 3}
    )
    hn_cfg = config.sources.hackernews.model_copy(
        update={"story_feeds": ["topstories"], "max_items_per_feed": 15, "min_score": 1}
    )
    arxiv_cfg = config.sources.arxiv.model_copy(
        update={"categories": ["cs.AI"], "max_results": 5, "page_size": 5}
    )
    rss_cfg = config.sources.rss.model_copy(update={"max_entries_per_feed": 5})

    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        collectors = [
            GitHubCollector(gh_cfg, client=client, token=settings.get_github_token()),
            HuggingFaceCollector(hf_cfg, client=client, token=settings.get_huggingface_token()),
            HackerNewsCollector(hn_cfg, client=client),
            ArxivCollector(arxiv_cfg, client=client),
            RSSCollector(rss_cfg, client=client),
        ]
        summary = await collect_all_sources(collectors, since)

    assert len(summary.succeeded_sources) >= 4
    assert summary.failed_sources == []
    assert len(summary.items) > 0
