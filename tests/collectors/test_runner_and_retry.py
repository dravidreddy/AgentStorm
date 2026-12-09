"""Unit tests for retry utility and collector failure isolation runner."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from app.collectors.base import BaseCollector
from app.collectors.runner import collect_all_sources
from app.models import Category, CollectedItem
from app.utils.retry import NonRetryableHTTPError, request_with_retry


async def test_request_with_retry_handles_transient_429_then_succeeds() -> None:
    calls = 0
    sleep_durations: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleep_durations.append(seconds)

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        resp = await request_with_retry(
            client,
            "GET",
            "https://api.example.com/data",
            max_attempts=3,
            sleep_fn=fake_sleep,
        )

    assert resp.status_code == 200
    assert calls == 2
    assert sleep_durations == [2.0]


async def test_request_with_retry_aborts_on_excessive_retry_after_and_404() -> None:
    def handler_large_wait(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "120"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_large_wait)) as client:
        with pytest.raises(NonRetryableHTTPError, match="> max_delay"):
            await request_with_retry(
                client,
                "GET",
                "https://api.example.com/data",
                max_delay=15.0,
            )

    def handler_404(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_404)) as client:
        with pytest.raises(NonRetryableHTTPError, match="HTTP 404"):
            await request_with_retry(client, "GET", "https://api.example.com/missing")


class _SuccessCollector(BaseCollector):
    source_name = "good_source"

    async def fetch(self, since: datetime) -> list[CollectedItem]:
        return [
            CollectedItem(
                external_id="item-1",
                title="Good Tool",
                category=Category.DEVELOPER_TOOL,
                source_name=self.source_name,
                source_url="https://example.com/good",
                discovered_at=since,
            )
        ]


class _FailingCollector(BaseCollector):
    source_name = "bad_source"

    async def fetch(self, since: datetime) -> list[CollectedItem]:
        raise httpx.ReadTimeout("Timed out")


async def test_collect_all_sources_isolates_failures() -> None:
    summary = await collect_all_sources(
        [_SuccessCollector(), _FailingCollector()],
        datetime.now(UTC),
    )
    assert summary.succeeded_sources == ["good_source"]
    assert summary.failed_sources == ["bad_source"]
    assert len(summary.items) == 1
    assert summary.items[0].title == "Good Tool"
