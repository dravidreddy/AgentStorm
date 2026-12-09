"""Hacker News Firebase API collector for relevant AI and developer stories."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime
from typing import Any

import httpx

from app.collectors.base import BaseCollector, clean_text, validate_http_url
from app.config.loader import HackerNewsSourceConfig
from app.models.technology import Category, CollectedItem, ensure_utc, utc_now
from app.utils.retry import NonRetryableHTTPError, request_with_retry

logger = logging.getLogger(__name__)

_DEFAULT_KEYWORDS = (
    "ai",
    "llm",
    "agent",
    "agentic",
    "mcp",
    "rag",
    "inference",
    "embedding",
    "vector",
    "transformer",
    "benchmark",
    "quantization",
    "multimodal",
    "open source",
    "machine learning",
)


def _compile_keyword_pattern(keywords: list[str]) -> re.Pattern[str]:
    tokens = keywords or list(_DEFAULT_KEYWORDS)
    parts: list[str] = []
    for kw in tokens:
        cleaned = kw.strip().lower()
        if not cleaned:
            continue
        escaped = re.escape(cleaned)
        if len(cleaned) <= 4 and " " not in cleaned:
            parts.append(rf"\b{escaped}\b")
        else:
            parts.append(escaped)
    if not parts:
        return re.compile(r"\b(?:ai|llm)\b", re.IGNORECASE)
    return re.compile("|".join(parts), re.IGNORECASE)


def _infer_hn_category(title: str, url: str | None) -> Category:
    haystack = f"{title} {url or ''}".lower()
    if "arxiv.org" in haystack or "paper" in haystack or "benchmark" in haystack:
        return Category.RESEARCH
    if "huggingface.co" in haystack or any(
        k in haystack for k in ("model", "weights", "gguf", "qwen", "llama", "deepseek", "gemini")
    ):
        return Category.MODEL
    if any(k in haystack for k in ("mcp", "a2a", "agent", "multi-agent")):
        return Category.AGENT_FRAMEWORK
    if any(k in haystack for k in ("vllm", "inference", "quantization", "cuda", "gpu", "serving")):
        return Category.INFRASTRUCTURE
    if "github.com" in haystack:
        return Category.OPEN_SOURCE
    return Category.DEVELOPER_TOOL


class HackerNewsCollector(BaseCollector):
    """Collects AI and developer-tool discussions from Hacker News Firebase API."""

    source_name = "hackernews"

    def __init__(
        self,
        config: HackerNewsSourceConfig,
        *,
        client: httpx.AsyncClient,
    ) -> None:
        self._config = config
        self._client = client
        self._keyword_re = _compile_keyword_pattern(config.keywords)

    async def _fetch_story_ids(self, feed_name: str) -> list[int]:
        url = f"{self._config.base_url.rstrip('/')}/{feed_name}.json"
        resp = await request_with_retry(self._client, "GET", url)
        payload = resp.json()
        if not isinstance(payload, list):
            raise NonRetryableHTTPError(
                resp.status_code,
                f"Unexpected Hacker News response schema from /{feed_name}.json",
            )
        ids: list[int] = []
        for entry in payload[: self._config.max_items_per_feed]:
            if isinstance(entry, int):
                ids.append(entry)
        return ids

    async def _fetch_item(
        self,
        story_id: int,
        semaphore: asyncio.Semaphore,
    ) -> dict[str, Any] | None:
        url = f"{self._config.base_url.rstrip('/')}/item/{story_id}.json"
        async with semaphore:
            try:
                resp = await request_with_retry(self._client, "GET", url)
                payload = resp.json()
            except Exception as exc:
                logger.warning("Failed to fetch HN story %d: %s", story_id, exc)
                return None
        return payload if isinstance(payload, dict) else None

    async def fetch(self, since: datetime) -> list[CollectedItem]:
        if not self._config.enabled:
            return []

        since_utc = ensure_utc(since) or utc_now()
        discovered_at = utc_now()

        feed_results = await asyncio.gather(
            *(self._fetch_story_ids(feed) for feed in self._config.story_feeds),
            return_exceptions=True,
        )

        feeds_by_id: dict[int, list[str]] = {}
        successful_feeds = 0
        for feed_name, result in zip(self._config.story_feeds, feed_results, strict=True):
            if isinstance(result, BaseException):
                logger.warning("Failed to fetch HN feed %s: %s", feed_name, result)
                continue
            successful_feeds += 1
            for story_id in result:
                feeds_by_id.setdefault(story_id, []).append(feed_name)

        if successful_feeds == 0 and self._config.story_feeds:
            raise NonRetryableHTTPError(503, "All Hacker News feeds failed")

        semaphore = asyncio.Semaphore(self._config.max_concurrency)
        story_ids = list(feeds_by_id.keys())
        raw_stories = await asyncio.gather(
            *(self._fetch_item(story_id, semaphore) for story_id in story_ids)
        )

        items: list[CollectedItem] = []
        for story_id, story in zip(story_ids, raw_stories, strict=True):
            if story is None or story.get("deleted") or story.get("dead"):
                continue
            if story.get("type") != "story":
                continue

            title = clean_text(story.get("title"), max_length=500)
            if not title:
                continue

            score = story.get("score")
            if not isinstance(score, int) or score < self._config.min_score:
                continue

            timestamp = story.get("time")
            published_at = (
                datetime.fromtimestamp(timestamp, tz=UTC)
                if isinstance(timestamp, (int, float))
                else None
            )
            if published_at is not None and published_at < since_utc:
                continue

            external_url = validate_http_url(story.get("url"))
            text_snippet = clean_text(story.get("text"), max_length=1000)
            searchable = f"{title} {external_url or ''} {text_snippet or ''}"
            if not self._keyword_re.search(searchable):
                continue

            hn_url = f"https://news.ycombinator.com/item?id={story_id}"
            descendants = story.get("descendants")
            items.append(
                CollectedItem(
                    external_id=str(story_id),
                    title=title,
                    description=text_snippet,
                    category=_infer_hn_category(title, external_url),
                    source_name=self.source_name,
                    source_url=hn_url,
                    canonical_url=external_url or hn_url,
                    published_at=published_at,
                    discovered_at=discovered_at,
                    author=story.get("by") if isinstance(story.get("by"), str) else None,
                    tags=feeds_by_id.get(story_id, []),
                    is_new_release=title.lower().startswith("show hn:"),
                    source_metrics={
                        "score": score,
                        "descendants": descendants if isinstance(descendants, int) else None,
                    },
                    metadata={
                        "hn_id": story_id,
                        "hn_url": hn_url,
                        "external_url": external_url,
                        "feeds": feeds_by_id.get(story_id, []),
                    },
                )
            )

        logger.info("HackerNewsCollector collected %d relevant stories", len(items))
        return items
