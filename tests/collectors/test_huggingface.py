"""Unit tests for HuggingFaceCollector."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx

from app.collectors.huggingface import HuggingFaceCollector
from app.config.loader import HuggingFaceSourceConfig
from app.models import Category


async def test_huggingface_collector_models_datasets_spaces_and_missing_fields() -> None:
    since = datetime(2026, 12, 8, 0, 0, tzinfo=UTC)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/models":
            sort = request.url.params.get("sort")
            if sort == "trendingScore":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": "org/new-model",
                            "author": "org",
                            "createdAt": "2026-12-09T01:00:00Z",
                            "lastModified": "2026-12-09T02:00:00Z",
                            "downloads": 1200,
                            "likes": 45,
                            "pipeline_tag": "text-generation",
                            "tags": ["transformers", "safetensors"],
                            "trendingScore": 88,
                        },
                        {
                            "id": "org/private-model",
                            "private": True,
                        },
                    ],
                )
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "org/new-model",
                        "createdAt": "2026-12-09T01:00:00Z",
                        "lastModified": "2026-12-09T02:00:00Z",
                    },
                    {
                        "id": "org/stale-model",
                        "createdAt": "2025-01-01T00:00:00Z",
                        "lastModified": "2025-02-01T00:00:00Z",
                    },
                    {
                        "id": "org/updated-model",
                        "createdAt": "2025-05-01T00:00:00Z",
                        "lastModified": "2026-12-08T12:00:00Z",
                    },
                ],
            )
        if request.url.path == "/api/datasets":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "org/eval-bench",
                        "createdAt": "2026-12-09T03:00:00Z",
                        "lastModified": "2026-12-09T03:00:00Z",
                        "description": "Evaluation dataset",
                    }
                ],
            )
        if request.url.path == "/api/spaces":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "org/demo-space",
                        "createdAt": "2026-12-09T04:00:00Z",
                        "lastModified": "2026-12-09T04:00:00Z",
                    }
                ],
            )
        return httpx.Response(404)

    config = HuggingFaceSourceConfig(include_datasets=True, include_spaces=True)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        collector = HuggingFaceCollector(config, client=client)
        items = await collector.fetch(since)

    by_id = {item.external_id: item for item in items}
    assert set(by_id.keys()) == {
        "model:org/new-model",
        "model:org/updated-model",
        "dataset:org/eval-bench",
        "space:org/demo-space",
    }

    assert by_id["model:org/new-model"].is_new_release is True
    assert by_id["model:org/new-model"].downloads == 1200
    assert by_id["model:org/new-model"].category == Category.MODEL

    assert by_id["model:org/updated-model"].is_new_release is False
    assert by_id["model:org/updated-model"].is_major_update is True
    assert by_id["model:org/updated-model"].downloads is None
    assert by_id["model:org/updated-model"].likes is None

    assert by_id["dataset:org/eval-bench"].category == Category.RESEARCH
    assert by_id["space:org/demo-space"].category == Category.DEVELOPER_TOOL
