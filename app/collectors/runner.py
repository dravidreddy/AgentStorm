"""Concurrent collector orchestration with per-source failure isolation."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

import httpx

from app.collectors.arxiv import ArxivCollector
from app.collectors.base import BaseCollector, CollectorResult
from app.collectors.github import GitHubCollector
from app.collectors.hackernews import HackerNewsCollector
from app.collectors.huggingface import HuggingFaceCollector
from app.collectors.rss import RSSCollector
from app.config.loader import AppConfig
from app.models.technology import CollectedItem

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CollectionSummary:
    """Aggregated output of running all configured collectors."""

    results: list[CollectorResult] = field(default_factory=list)
    items: list[CollectedItem] = field(default_factory=list)

    @property
    def succeeded_sources(self) -> list[str]:
        return [r.source_name for r in self.results if r.succeeded]

    @property
    def failed_sources(self) -> list[str]:
        return [r.source_name for r in self.results if not r.succeeded]


def build_collectors(config: AppConfig, client: httpx.AsyncClient) -> list[BaseCollector]:
    """Instantiate enabled collectors from validated application configuration."""
    collectors: list[BaseCollector] = []
    if config.sources.github.enabled:
        collectors.append(
            GitHubCollector(
                config.sources.github,
                client=client,
                token=config.settings.get_github_token(),
            )
        )
    if config.sources.huggingface.enabled:
        collectors.append(
            HuggingFaceCollector(
                config.sources.huggingface,
                client=client,
                token=config.settings.get_huggingface_token(),
            )
        )
    if config.sources.hackernews.enabled:
        collectors.append(HackerNewsCollector(config.sources.hackernews, client=client))
    if config.sources.arxiv.enabled:
        collectors.append(ArxivCollector(config.sources.arxiv, client=client))
    if config.sources.rss.enabled:
        collectors.append(RSSCollector(config.sources.rss, client=client))
    return collectors


async def _run_single_collector(collector: BaseCollector, since: datetime) -> CollectorResult:
    started = time.monotonic()
    try:
        items = await collector.fetch(since)
        duration_ms = int((time.monotonic() - started) * 1000)
        return CollectorResult(
            source_name=collector.source_name,
            items=items,
            succeeded=True,
            duration_ms=duration_ms,
        )
    except Exception as exc:
        duration_ms = int((time.monotonic() - started) * 1000)
        logger.exception("Collector '%s' failed after %dms", collector.source_name, duration_ms)
        return CollectorResult(
            source_name=collector.source_name,
            items=[],
            succeeded=False,
            error=f"{type(exc).__name__}: {exc}",
            duration_ms=duration_ms,
        )


async def collect_all_sources(
    collectors: Sequence[BaseCollector],
    since: datetime,
) -> CollectionSummary:
    """Run all collectors concurrently, isolating failures per source."""
    if not collectors:
        return CollectionSummary()

    results = await asyncio.gather(
        *(_run_single_collector(collector, since) for collector in collectors)
    )
    all_items: list[CollectedItem] = []
    for res in results:
        all_items.extend(res.items)
        if res.succeeded:
            logger.info(
                "Collector summary: source=%s status=ok items=%d duration_ms=%d",
                res.source_name,
                len(res.items),
                res.duration_ms,
            )
        else:
            logger.error(
                "Collector summary: source=%s status=failed error=%s duration_ms=%d",
                res.source_name,
                res.error,
                res.duration_ms,
            )

    return CollectionSummary(results=list(results), items=all_items)
