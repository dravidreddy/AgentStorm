"""Unit tests for ArxivCollector."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx

from app.collectors.arxiv import ArxivCollector
from app.config.loader import ArxivSourceConfig
from app.models import Category

_PAGE_1_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2612.00001v1</id>
    <updated>2026-12-09T03:00:00Z</updated>
    <published>2026-12-09T03:00:00Z</published>
    <title>Scaling Multi-Agent   Reasoning</title>
    <summary>We study multi-agent coordination.</summary>
    <author><name>Jane Doe</name></author>
    <author><name>John Smith</name></author>
    <arxiv:primary_category term="cs.MA"/>
    <category term="cs.MA"/>
    <category term="cs.AI"/>
    <link href="http://arxiv.org/abs/2612.00001v1" rel="alternate" type="text/html"/>
  </entry>
</feed>"""

_PAGE_2_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2611.99999v2</id>
    <updated>2026-12-01T00:00:00Z</updated>
    <published>2026-11-30T00:00:00Z</published>
    <title>Old Paper</title>
    <summary>Should be filtered out by date cutoff.</summary>
    <link href="http://arxiv.org/abs/2611.99999v2" rel="alternate" type="text/html"/>
  </entry>
</feed>"""


async def test_arxiv_collector_pagination_and_canonical_id() -> None:
    since = datetime(2026, 12, 8, 0, 0, tzinfo=UTC)
    sleep_calls: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    def handler(request: httpx.Request) -> httpx.Response:
        start = int(request.url.params.get("start", "0"))
        if start == 0:
            return httpx.Response(200, text=_PAGE_1_XML)
        return httpx.Response(200, text=_PAGE_2_XML)

    config = ArxivSourceConfig(
        categories=["cs.MA", "cs.AI"],
        max_results=2,
        page_size=1,
        request_delay_seconds=3.0,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        collector = ArxivCollector(config, client=client, sleep_fn=fake_sleep)
        items = await collector.fetch(since)

    assert sleep_calls == [3.0]
    assert len(items) == 1
    paper = items[0]
    assert paper.external_id == "2612.00001"
    assert paper.title == "Scaling Multi-Agent Reasoning"
    assert paper.category == Category.RESEARCH
    assert str(paper.canonical_url) == "https://arxiv.org/abs/2612.00001"
    assert paper.author == "Jane Doe, John Smith"
    assert paper.is_new_release is True
