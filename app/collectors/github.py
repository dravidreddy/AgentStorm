"""GitHub REST API collector for AI and developer repositories."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import httpx

from app.collectors.base import BaseCollector, clean_text, validate_http_url
from app.config.loader import GitHubSourceConfig
from app.models.technology import Category, CollectedItem, ensure_utc, utc_now
from app.utils.retry import NonRetryableHTTPError, request_with_retry

logger = logging.getLogger(__name__)


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return ensure_utc(parsed)


def _infer_github_category(topics: list[str], description: str | None) -> Category:
    haystack = " ".join(topics).lower() + " " + (description or "").lower()
    if any(k in haystack for k in ("mcp", "a2a", "agent", "multi-agent", "agentic")):
        return Category.AGENT_FRAMEWORK
    if any(
        k in haystack
        for k in ("inference", "vllm", "quantization", "serving", "cuda", "runtime")
    ):
        return Category.INFRASTRUCTURE
    if any(k in haystack for k in ("cli", "sdk", "ide", "devtools", "developer-tool", "copilot")):
        return Category.DEVELOPER_TOOL
    if any(k in haystack for k in ("benchmark", "evaluation", "arxiv", "paper", "dataset")):
        return Category.RESEARCH
    if any(k in haystack for k in ("llm", "language-model", "multimodal", "vision-language")):
        return Category.MODEL
    return Category.OPEN_SOURCE


class GitHubCollector(BaseCollector):
    """Collects newly created and recently active repositories via GitHub REST API."""

    source_name = "github"

    def __init__(
        self,
        config: GitHubSourceConfig,
        *,
        client: httpx.AsyncClient,
        token: str | None = None,
    ) -> None:
        self._config = config
        self._client = client
        self._token = token

    def _build_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "AgentStorm/0.1",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    async def _fetch_latest_release(
        self,
        full_name: str,
        headers: dict[str, str],
    ) -> dict[str, Any] | None:
        url = f"{self._config.base_url.rstrip('/')}/repos/{full_name}/releases/latest"
        try:
            resp = await request_with_retry(
                self._client,
                "GET",
                url,
                headers=headers,
                allowed_statuses=(200, 404),
            )
        except Exception as exc:
            logger.debug("Skipping release lookup for %s: %s", full_name, exc)
            return None

        if resp.status_code == 404:
            return None
        try:
            payload = resp.json()
        except ValueError:
            return None
        if not isinstance(payload, dict):
            return None
        return {
            "tag_name": payload.get("tag_name"),
            "name": payload.get("name"),
            "published_at": payload.get("published_at"),
            "html_url": payload.get("html_url"),
        }

    async def fetch(self, since: datetime) -> list[CollectedItem]:
        if not self._config.enabled:
            return []

        since_utc = ensure_utc(since) or utc_now()
        since_date = since_utc.strftime("%Y-%m-%d")
        headers = self._build_headers()
        base_url = self._config.base_url.rstrip("/")
        search_url = f"{base_url}/search/repositories"

        seen_repos: dict[str, dict[str, Any]] = {}
        matched_topics: dict[str, set[str]] = {}

        topics = self._config.topics or ["llm", "agent"]
        for topic in topics:
            query = (
                f"topic:{topic} pushed:>={since_date} "
                f"stars:>={self._config.min_stars} fork:false archived:false"
            )
            for page in range(1, self._config.max_pages + 1):
                params = {
                    "q": query,
                    "sort": "updated",
                    "order": "desc",
                    "per_page": self._config.per_page,
                    "page": page,
                }
                resp = await request_with_retry(
                    self._client,
                    "GET",
                    search_url,
                    params=params,
                    headers=headers,
                )
                payload = resp.json()
                if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
                    raise NonRetryableHTTPError(
                        resp.status_code,
                        "Unexpected GitHub search response schema",
                    )

                raw_items = payload["items"]
                for repo in raw_items:
                    if not isinstance(repo, dict):
                        continue
                    full_name = repo.get("full_name")
                    if not isinstance(full_name, str) or not full_name.strip():
                        continue
                    key = full_name.lower()
                    seen_repos[key] = repo
                    matched_topics.setdefault(key, set()).add(topic)

                if len(raw_items) < self._config.per_page:
                    break

        discovered_at = utc_now()
        sorted_entries = sorted(
            seen_repos.items(),
            key=lambda kv: int(kv[1].get("stargazers_count") or 0),
            reverse=True,
        )

        releases_by_repo: dict[str, dict[str, Any]] = {}
        if self._config.fetch_latest_releases and self._config.max_release_lookups > 0:
            for key, repo in sorted_entries[: self._config.max_release_lookups]:
                full_name = str(repo["full_name"])
                release = await self._fetch_latest_release(full_name, headers)
                if release is not None:
                    releases_by_repo[key] = release

        items: list[CollectedItem] = []
        for key, repo in sorted_entries:
            html_url = validate_http_url(repo.get("html_url"))
            full_name = repo.get("full_name")
            if not html_url or not isinstance(full_name, str):
                continue

            created_at = _parse_iso_datetime(repo.get("created_at"))
            pushed_at = _parse_iso_datetime(repo.get("pushed_at"))
            updated_at = _parse_iso_datetime(repo.get("updated_at"))
            repo_topics = [
                str(t).strip()
                for t in (repo.get("topics") or [])
                if isinstance(t, str) and t.strip()
            ]
            description = clean_text(repo.get("description"), max_length=1000)

            owner_obj = repo.get("owner")
            owner_login = (
                owner_obj.get("login")
                if isinstance(owner_obj, dict) and isinstance(owner_obj.get("login"), str)
                else None
            )

            release = releases_by_repo.get(key)
            release_published_at = (
                _parse_iso_datetime(release.get("published_at")) if release else None
            )
            is_new_release = bool(created_at is not None and created_at >= since_utc)
            is_major_update = bool(
                not is_new_release
                and release_published_at is not None
                and release_published_at >= since_utc
            )

            stars = repo.get("stargazers_count")
            forks = repo.get("forks_count")
            open_issues = repo.get("open_issues_count")

            tags = sorted(set(repo_topics) | matched_topics.get(key, set()))
            metadata: dict[str, Any] = {
                "full_name": full_name,
                "language": repo.get("language"),
                "open_issues": open_issues,
                "pushed_at": pushed_at.isoformat() if pushed_at else None,
                "updated_at": updated_at.isoformat() if updated_at else None,
                "matched_topics": sorted(matched_topics.get(key, set())),
            }
            if release is not None:
                metadata["latest_release"] = release

            items.append(
                CollectedItem(
                    external_id=full_name,
                    title=str(repo.get("name") or full_name),
                    description=description,
                    category=_infer_github_category(repo_topics, description),
                    source_name=self.source_name,
                    source_url=html_url,
                    canonical_url=html_url,
                    published_at=created_at,
                    discovered_at=discovered_at,
                    author=owner_login,
                    github_stars=int(stars) if isinstance(stars, int) and stars >= 0 else None,
                    github_forks=int(forks) if isinstance(forks, int) and forks >= 0 else None,
                    tags=tags,
                    is_new_release=is_new_release,
                    is_major_update=is_major_update,
                    source_metrics={
                        "stars": stars,
                        "forks": forks,
                        "open_issues": open_issues,
                    },
                    metadata=metadata,
                )
            )

        logger.info("GitHubCollector collected %d repositories", len(items))
        return items
