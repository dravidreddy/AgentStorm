"""Hugging Face Hub API collector for models, datasets, and spaces."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import httpx

from app.collectors.base import BaseCollector, clean_text, validate_http_url
from app.config.loader import HuggingFaceSourceConfig
from app.models.technology import Category, CollectedItem, ensure_utc, utc_now
from app.utils.retry import NonRetryableHTTPError, request_with_retry

logger = logging.getLogger(__name__)


def _parse_hf_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return ensure_utc(parsed)


class HuggingFaceCollector(BaseCollector):
    """Collects new, updated, and trending artifacts from Hugging Face Hub."""

    source_name = "huggingface"

    def __init__(
        self,
        config: HuggingFaceSourceConfig,
        *,
        client: httpx.AsyncClient,
        token: str | None = None,
    ) -> None:
        self._config = config
        self._client = client
        self._token = token

    def _build_headers(self) -> dict[str, str]:
        headers = {"User-Agent": "AgentStorm/0.1"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    async def _fetch_endpoint(
        self,
        endpoint: str,
        *,
        sort: str,
        limit: int,
        headers: dict[str, str],
    ) -> list[dict[str, Any]]:
        url = f"{self._config.base_url.rstrip('/')}/{endpoint}"
        params = {
            "sort": sort,
            "direction": -1,
            "limit": limit,
            "full": "true",
        }
        resp = await request_with_retry(
            self._client,
            "GET",
            url,
            params=params,
            headers=headers,
        )
        payload = resp.json()
        if not isinstance(payload, list):
            raise NonRetryableHTTPError(
                resp.status_code,
                f"Unexpected Hugging Face response schema from /{endpoint}",
            )
        return [item for item in payload if isinstance(item, dict)]

    def _normalize_entry(
        self,
        entry: dict[str, Any],
        *,
        artifact_type: str,
        from_trending: bool,
        since_utc: datetime,
        discovered_at: datetime,
    ) -> CollectedItem | None:
        if entry.get("private") or entry.get("disabled"):
            return None

        hub_id = entry.get("id") or entry.get("modelId")
        if not isinstance(hub_id, str) or not hub_id.strip():
            return None

        if artifact_type == "model":
            raw_url = f"https://huggingface.co/{hub_id}"
            category = Category.MODEL
        elif artifact_type == "dataset":
            raw_url = f"https://huggingface.co/datasets/{hub_id}"
            category = Category.RESEARCH
        else:
            raw_url = f"https://huggingface.co/spaces/{hub_id}"
            category = Category.DEVELOPER_TOOL

        validated_url = validate_http_url(raw_url)
        if not validated_url:
            return None

        created_at = _parse_hf_datetime(entry.get("createdAt"))
        last_modified = _parse_hf_datetime(entry.get("lastModified"))

        # Keep items updated/created since cutoff or explicitly trending
        if (
            not from_trending
            and last_modified is not None
            and last_modified < since_utc
            and (created_at is None or created_at < since_utc)
        ):
            return None

        is_new_release = bool(created_at is not None and created_at >= since_utc)
        is_major_update = bool(
            not is_new_release and last_modified is not None and last_modified >= since_utc
        )

        author = entry.get("author")
        if not isinstance(author, str) and "/" in hub_id:
            author = hub_id.split("/", 1)[0]

        tags = [
            str(t).strip()
            for t in (entry.get("tags") or [])
            if isinstance(t, str) and t.strip()
        ]
        pipeline_tag = entry.get("pipeline_tag")
        if isinstance(pipeline_tag, str) and pipeline_tag.strip() and pipeline_tag not in tags:
            tags.append(pipeline_tag.strip())

        description = clean_text(entry.get("description"), max_length=1000)
        if description is None and isinstance(pipeline_tag, str) and pipeline_tag.strip():
            description = f"Hugging Face {artifact_type} ({pipeline_tag.strip()})"

        downloads = entry.get("downloads")
        likes = entry.get("likes")
        trending_score = entry.get("trendingScore")

        return CollectedItem(
            external_id=f"{artifact_type}:{hub_id}",
            title=hub_id,
            description=description,
            category=category,
            source_name=self.source_name,
            source_url=validated_url,
            canonical_url=validated_url,
            published_at=created_at or last_modified,
            discovered_at=discovered_at,
            author=author if isinstance(author, str) else None,
            downloads=int(downloads) if isinstance(downloads, int) and downloads >= 0 else None,
            likes=int(likes) if isinstance(likes, int) and likes >= 0 else None,
            tags=tags,
            is_new_release=is_new_release,
            is_major_update=is_major_update,
            source_metrics={
                "downloads": downloads,
                "likes": likes,
                "trending_score": trending_score,
            },
            metadata={
                "artifact_type": artifact_type,
                "hub_id": hub_id,
                "pipeline_tag": pipeline_tag,
                "library_name": entry.get("library_name"),
                "gated": entry.get("gated"),
                "last_modified": last_modified.isoformat() if last_modified else None,
                "trending_score": trending_score,
            },
        )

    async def fetch(self, since: datetime) -> list[CollectedItem]:
        if not self._config.enabled:
            return []

        since_utc = ensure_utc(since) or utc_now()
        discovered_at = utc_now()
        headers = self._build_headers()

        records_by_id: dict[str, CollectedItem] = {}

        # Models: query both trendingScore and lastModified
        trending_models = await self._fetch_endpoint(
            "models",
            sort="trendingScore",
            limit=self._config.models_limit,
            headers=headers,
        )
        modified_models = await self._fetch_endpoint(
            "models",
            sort="lastModified",
            limit=self._config.models_limit,
            headers=headers,
        )

        for entry in trending_models:
            item = self._normalize_entry(
                entry,
                artifact_type="model",
                from_trending=True,
                since_utc=since_utc,
                discovered_at=discovered_at,
            )
            if item is not None:
                records_by_id[item.external_id] = item

        for entry in modified_models:
            item = self._normalize_entry(
                entry,
                artifact_type="model",
                from_trending=False,
                since_utc=since_utc,
                discovered_at=discovered_at,
            )
            if item is not None:
                records_by_id.setdefault(item.external_id, item)

        if self._config.include_datasets:
            datasets = await self._fetch_endpoint(
                "datasets",
                sort="trendingScore",
                limit=self._config.datasets_limit,
                headers=headers,
            )
            for entry in datasets:
                item = self._normalize_entry(
                    entry,
                    artifact_type="dataset",
                    from_trending=True,
                    since_utc=since_utc,
                    discovered_at=discovered_at,
                )
                if item is not None:
                    records_by_id.setdefault(item.external_id, item)

        if self._config.include_spaces:
            spaces = await self._fetch_endpoint(
                "spaces",
                sort="trendingScore",
                limit=self._config.spaces_limit,
                headers=headers,
            )
            for entry in spaces:
                item = self._normalize_entry(
                    entry,
                    artifact_type="space",
                    from_trending=True,
                    since_utc=since_utc,
                    discovered_at=discovered_at,
                )
                if item is not None:
                    records_by_id.setdefault(item.external_id, item)

        items = list(records_by_id.values())
        logger.info("HuggingFaceCollector collected %d artifacts", len(items))
        return items
