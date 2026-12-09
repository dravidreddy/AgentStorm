"""arXiv API collector for AI research papers."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import feedparser
import httpx

from app.collectors.base import BaseCollector, clean_text, validate_http_url
from app.config.loader import ArxivSourceConfig
from app.models.technology import Category, CollectedItem, ensure_utc, utc_now
from app.utils.retry import request_with_retry

logger = logging.getLogger(__name__)

_ARXIV_ID_RE = re.compile(r"/abs/([^/]+?)(?:v\d+)?$")


def _parse_struct_time(value: time.struct_time | None) -> datetime | None:
    if value is None:
        return None
    return datetime(
        value.tm_year,
        value.tm_mon,
        value.tm_mday,
        value.tm_hour,
        value.tm_min,
        value.tm_sec,
        tzinfo=UTC,
    )


def _extract_arxiv_id(entry_id: str | None) -> str | None:
    if not entry_id:
        return None
    match = _ARXIV_ID_RE.search(entry_id.strip())
    if match:
        return match.group(1)
    return entry_id.strip().rsplit("/", 1)[-1] or None


class ArxivCollector(BaseCollector):
    """Collects recent AI papers from the arXiv Atom query API."""

    source_name = "arxiv"

    def __init__(
        self,
        config: ArxivSourceConfig,
        *,
        client: httpx.AsyncClient,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._config = config
        self._client = client
        self._sleep_fn = sleep_fn

    async def fetch(self, since: datetime) -> list[CollectedItem]:
        if not self._config.enabled:
            return []

        categories = self._config.categories or ["cs.AI", "cs.LG", "cs.CL", "cs.MA", "cs.CV"]
        since_utc = ensure_utc(since) or utc_now()
        discovered_at = utc_now()

        search_query = " OR ".join(f"cat:{cat}" for cat in categories)
        base_url = self._config.base_url
        headers = {"User-Agent": "AgentStorm/0.1 (research-intelligence-collector)"}

        items: list[CollectedItem] = []
        seen_ids: set[str] = set()
        start = 0

        while start < self._config.max_results:
            batch_size = min(self._config.page_size, self._config.max_results - start)
            if start > 0 and self._config.request_delay_seconds > 0:
                await self._sleep_fn(self._config.request_delay_seconds)

            params = {
                "search_query": search_query,
                "start": start,
                "max_results": batch_size,
                "sortBy": "submittedDate",
                "sortOrder": "descending",
            }
            resp = await request_with_retry(
                self._client,
                "GET",
                base_url,
                params=params,
                headers=headers,
            )
            parsed = feedparser.parse(resp.text)
            entries: list[Any] = list(parsed.entries or [])
            if not entries:
                break

            older_only = True
            for entry in entries:
                paper_id = _extract_arxiv_id(entry.get("id"))
                if not paper_id or paper_id in seen_ids:
                    continue

                published_at = _parse_struct_time(entry.get("published_parsed"))
                updated_at = _parse_struct_time(entry.get("updated_parsed"))
                effective_dt = updated_at or published_at
                if effective_dt is not None and effective_dt >= since_utc:
                    older_only = False
                elif effective_dt is not None and effective_dt < since_utc:
                    continue

                title = clean_text(entry.get("title"), max_length=500)
                if not title:
                    continue

                summary = clean_text(entry.get("summary"), max_length=2000)
                canonical_url = f"https://arxiv.org/abs/{paper_id}"
                source_url = validate_http_url(entry.get("link")) or canonical_url

                authors = [
                    name.strip()
                    for a in (entry.get("authors") or [])
                    if isinstance(a, dict)
                    and isinstance((name := a.get("name")), str)
                    and name.strip()
                ]
                tags = [
                    term.strip()
                    for t in (entry.get("tags") or [])
                    if isinstance(t, dict)
                    and isinstance((term := t.get("term")), str)
                    and term.strip()
                ]

                is_new_release = bool(published_at is not None and published_at >= since_utc)
                is_major_update = bool(
                    not is_new_release and updated_at is not None and updated_at >= since_utc
                )

                seen_ids.add(paper_id)
                items.append(
                    CollectedItem(
                        external_id=paper_id,
                        title=title,
                        description=summary,
                        category=Category.RESEARCH,
                        source_name=self.source_name,
                        source_url=source_url,
                        canonical_url=canonical_url,
                        published_at=published_at,
                        discovered_at=discovered_at,
                        author=", ".join(authors[:3]) if authors else None,
                        tags=tags,
                        is_new_release=is_new_release,
                        is_major_update=is_major_update,
                        source_metrics={"author_count": len(authors)},
                        metadata={
                            "arxiv_id": paper_id,
                            "authors": authors,
                            "updated_at": updated_at.isoformat() if updated_at else None,
                            "primary_category": (
                                entry.get("arxiv_primary_category", {}).get("term")
                                if isinstance(entry.get("arxiv_primary_category"), dict)
                                else None
                            ),
                        },
                    )
                )

            if len(entries) < batch_size or older_only:
                break
            start += len(entries)

        logger.info("ArxivCollector collected %d papers", len(items))
        return items
