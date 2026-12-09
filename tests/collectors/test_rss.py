"""Unit tests for RSSCollector."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx

from app.collectors.rss import RSSCollector
from app.config.loader import RSSFeedEntry, RSSSourceConfig

_VALID_RSS = """<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0">
  <channel>
    <title>OpenAI News</title>
    <item>
      <title>Introducing Next-Gen Reasoning Model</title>
      <link>https://openai.com/index/next-gen-model/</link>
      <pubDate>Wed, 09 Dec 2026 04:00:00 GMT</pubDate>
      <description>New reasoning capabilities and API support.</description>
    </item>
    <item>
      <title>Older Post From Last Month</title>
      <link>https://openai.com/index/old-post/</link>
      <pubDate>Sun, 01 Nov 2026 04:00:00 GMT</pubDate>
      <description>Should be filtered by cutoff.</description>
    </item>
  </channel>
</rss>"""


async def test_rss_collector_skips_failed_feed_and_keeps_valid_entries() -> None:
    since = datetime(2026, 12, 8, 0, 0, tzinfo=UTC)

    def handler(request: httpx.Request) -> httpx.Response:
        if "broken.example" in str(request.url):
            return httpx.Response(500, text="Server error")
        return httpx.Response(200, text=_VALID_RSS)

    config = RSSSourceConfig(
        feeds=[
            RSSFeedEntry(name="Broken Feed", url="https://broken.example/rss.xml"),
            RSSFeedEntry(
                name="OpenAI News",
                organization="OpenAI",
                url="https://openai.com/news/rss.xml",
            ),
        ]
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        collector = RSSCollector(config, client=client)
        items = await collector.fetch(since)

    assert len(items) == 1
    assert items[0].title == "Introducing Next-Gen Reasoning Model"
    assert items[0].author == "OpenAI"
    assert items[0].is_new_release is True
    assert items[0].metadata["feed_name"] == "OpenAI News"
