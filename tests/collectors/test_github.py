"""Unit tests for GitHubCollector."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.collectors.github import GitHubCollector
from app.config.loader import GitHubSourceConfig
from app.models import Category
from app.utils.retry import NonRetryableHTTPError


def _make_repo(
    full_name: str,
    *,
    created_at: str,
    pushed_at: str,
    stars: int = 120,
    topics: list[str] | None = None,
    description: str | None = "AI tool",
) -> dict:
    owner, name = full_name.split("/", 1)
    return {
        "full_name": full_name,
        "name": name,
        "html_url": f"https://github.com/{full_name}",
        "description": description,
        "owner": {"login": owner},
        "created_at": created_at,
        "updated_at": pushed_at,
        "pushed_at": pushed_at,
        "stargazers_count": stars,
        "forks_count": 15,
        "open_issues_count": 3,
        "language": "Python",
        "topics": topics or [],
    }


async def test_github_collector_pagination_releases_and_new_vs_old() -> None:
    since = datetime(2026, 12, 8, 0, 0, tzinfo=UTC)
    now_iso = "2026-12-09T06:00:00Z"
    old_iso = "2024-03-01T00:00:00Z"

    seen_auth_headers: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth_headers.append(request.headers.get("Authorization"))
        if request.url.path == "/search/repositories":
            page = int(request.url.params.get("page", "1"))
            if page == 1:
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            _make_repo(
                                "acme/new-mcp",
                                created_at=now_iso,
                                pushed_at=now_iso,
                                stars=200,
                                topics=["mcp", "agent"],
                            ),
                            _make_repo(
                                "acme/old-vllm",
                                created_at=old_iso,
                                pushed_at=now_iso,
                                stars=500,
                                topics=["inference"],
                                description=None,
                            ),
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "items": [
                        _make_repo(
                            "acme/page2-repo",
                            created_at=now_iso,
                            pushed_at=now_iso,
                            stars=50,
                        )
                    ]
                },
            )
        if request.url.path == "/repos/acme/old-vllm/releases/latest":
            return httpx.Response(
                200,
                json={
                    "tag_name": "v2.0.0",
                    "name": "v2.0.0",
                    "published_at": now_iso,
                    "html_url": "https://github.com/acme/old-vllm/releases/tag/v2.0.0",
                },
            )
        if request.url.path.endswith("/releases/latest"):
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(404)

    config = GitHubSourceConfig(
        topics=["mcp"],
        per_page=2,
        max_pages=2,
        fetch_latest_releases=True,
        max_release_lookups=5,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        collector = GitHubCollector(config, client=client, token="ghp_test_token")
        items = await collector.fetch(since)

    assert all(h == "Bearer ghp_test_token" for h in seen_auth_headers)
    assert len(items) == 3

    by_id = {item.external_id: item for item in items}
    assert by_id["acme/new-mcp"].is_new_release is True
    assert by_id["acme/new-mcp"].category == Category.AGENT_FRAMEWORK

    assert by_id["acme/old-vllm"].is_new_release is False
    assert by_id["acme/old-vllm"].is_major_update is True
    assert by_id["acme/old-vllm"].description is None
    assert by_id["acme/old-vllm"].category == Category.INFRASTRUCTURE
    assert by_id["acme/old-vllm"].metadata["latest_release"]["tag_name"] == "v2.0.0"


async def test_github_collector_handles_rate_limit_403_without_hanging() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            headers={"X-RateLimit-Remaining": "0"},
            json={"message": "API rate limit exceeded"},
        )

    config = GitHubSourceConfig(topics=["llm"], per_page=10, max_pages=1)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        collector = GitHubCollector(config, client=client)
        with pytest.raises(NonRetryableHTTPError, match="Rate limit exhausted"):
            await collector.fetch(datetime.now(UTC) - timedelta(days=1))
