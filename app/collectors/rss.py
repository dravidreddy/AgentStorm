"""RSS/Atom collector for official AI lab and technology announcements."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

import feedparser
import httpx

from app.collectors.base import BaseCollector, clean_text, validate_http_url
from app.config.loader import RSSFeedEntry, RSSSourceConfig
from app.models.technology import Category, CollectedItem, ensure_utc, utc_now
from app.utils.retry import request_with_retry

logger = logging.getLogger(__name__)


def _parse_entry_time(entry: Any) -> datetime | None:
    parsed_tuple: time.struct_time | None = entry.get("published_parsed") or entry.get(
        "updated_parsed"
    )
    if parsed_tuple is None:
        return None
    return datetime(
        parsed_tuple.tm_year,
        parsed_tuple.tm_mon,
        parsed_tuple.tm_mday,
        parsed_tuple.tm_hour,
        parsed_tuple.tm_min,
        parsed_tuple.tm_sec,
        tzinfo=UTC,
    )


def _infer_rss_category(title: str, summary: str | None) -> Category:
    text = f"{title} {summary or ''}".lower()
    if any(k in text for k in ("research", "paper", "benchmark", "eval")):
        return Category.RESEARCH
    if any(k in text for k in ("agent", "mcp", "tool use", "multi-agent")):
        return Category.AGENT_FRAMEWORK
    if any(k in text for k in ("sdk", "api", "cli", "developer", "codex")):
        return Category.DEVELOPER_TOOL
    if any(k in text for k in ("gpu", "cuda", "inference", "tensorrt", "nim", "serving")):
        return Category.INFRASTRUCTURE
    if any(k in text for k in ("open source", "open-source", "open weight", "github")):
        return Category.OPEN_SOURCE
    return Category.MODEL


class RSSCollector(BaseCollector):
    """Collects official announcements from verified RSS/Atom feeds."""

    source_name = "rss"

    def __init__(
        self,
        config: RSSSourceConfig,
        *,
        client: httpx.AsyncClient,
    ) -> None:
        self._config = config
        self._client = client

    async def _fetch_feed(
        self,
        feed: RSSFeedEntry,
        *,
        since_utc: datetime,
        discovered_at: datetime,
    ) -> list[CollectedItem]:
        feed_url = validate_http_url(feed.url)
        if not feed_url:
            logger.warning("Skipping RSS feed '%s' with invalid URL: %s", feed.name, feed.url)
            return []

        headers = {"User-Agent": "AgentStorm/0.1"}
        resp = await request_with_retry(self._client, "GET", feed_url, headers=headers)
        parsed = feedparser.parse(resp.text)
        entries = list(parsed.entries or [])
        if parsed.bozo and not entries:
            logger.warning("RSS feed '%s' failed XML parsing cleanly", feed.name)
            return []

        collected: list[CollectedItem] = []
        for entry in entries[: self._config.max_entries_per_feed]:
            link = validate_http_url(entry.get("link"))
            if not link:
                continue

            title = clean_text(entry.get("title"), max_length=500)
            if not title:
                continue

            published_at = _parse_entry_time(entry)
            if published_at is not None and published_at < since_utc:
                continue

            summary = clean_text(entry.get("summary") or entry.get("description"), max_length=1500)
            external_id = str(entry.get("id") or link)
            tags = [
                t.get("term").strip()
                for t in (entry.get("tags") or [])
                if isinstance(t, dict) and isinstance(t.get("term"), str) and t.get("term").strip()
            ]
            author = entry.get("author")
            if not isinstance(author, str) or not author.strip():
                author = feed.organization or feed.name

            collected.append(
                CollectedItem(
                    external_id=external_id,
                    title=title,
                    description=summary,
                    category=_infer_rss_category(title, summary),
                    source_name=self.source_name,
                    source_url=link,
                    canonical_url=link,
                    published_at=published_at,
                    discovered_at=discovered_at,
                    author=author,
                    tags=tags,
                    is_new_release=published_at is not None and published_at >= since_utc,
                    source_metrics={},
                    metadata={
                        "feed_name": feed.name,
                        "feed_url": feed_url,
                        "organization": feed.organization,
                    },
                )
            )
        return collected

    async def fetch(self, since: datetime) -> list[CollectedItem]:
        if not self._config.enabled:
            return []

        since_utc = ensure_utc(since) or utc_now()
        discovered_at = utc_now()

        items: list[CollectedItem] = []
        seen_links: set[str] = set()

        for feed in self._config.feeds:
            if not feed.enabled:
                continue
            try:
                feed_items = await self._fetch_feed(
                    feed,
                    since_utc=since_utc,
                    discovered_at=discovered_at,
                )
            except Exception as exc:
                # Per spec: skip failed RSS feed and continue remaining feeds
                logger.warning("RSS feed '%s' failed and will be skipped: %s", feed.name, exc)
                continue

            for item in feed_items:
                link_key = str(item.source_url)
                if link_key not in seen_links:
                    seen_links.add(link_key)
                    items.append(item)

        logger.info("RSSCollector collected %d announcements", len(items))
        return items
