"""Selective primary-source enrichment for top shortlisted candidates."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence

import httpx

from app.intelligence.ranking import RankedCandidate
from app.utils.retry import request_with_retry

logger = logging.getLogger(__name__)

_MAX_DOC_CHARS = 4000


async def _fetch_github_readme(
    client: httpx.AsyncClient,
    full_name: str,
    *,
    github_token: str | None = None,
) -> str | None:
    url = f"https://api.github.com/repos/{full_name}/readme"
    headers = {
        "Accept": "application/vnd.github.raw+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "AgentStorm/0.1",
    }
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"

    resp = await request_with_retry(
        client,
        "GET",
        url,
        headers=headers,
        max_attempts=2,
        allowed_statuses=(200, 404),
    )
    if resp.status_code != 200:
        return None
    text = resp.text.strip()
    return text[:_MAX_DOC_CHARS] if text else None


async def _fetch_huggingface_card(
    client: httpx.AsyncClient,
    canonical_key: str,
    *,
    hf_token: str | None = None,
) -> str | None:
    # canonical_key format: huggingface:model:org/name or huggingface:dataset:org/name
    parts = canonical_key.split(":", 2)
    if len(parts) != 3:
        return None
    artifact_type, hub_id = parts[1], parts[2]
    if artifact_type == "model":
        url = f"https://huggingface.co/{hub_id}/raw/main/README.md"
    elif artifact_type == "dataset":
        url = f"https://huggingface.co/datasets/{hub_id}/raw/main/README.md"
    elif artifact_type == "space":
        url = f"https://huggingface.co/spaces/{hub_id}/raw/main/README.md"
    else:
        return None

    headers = {"User-Agent": "AgentStorm/0.1"}
    if hf_token:
        headers["Authorization"] = f"Bearer {hf_token}"

    resp = await request_with_retry(
        client,
        "GET",
        url,
        headers=headers,
        max_attempts=2,
        allowed_statuses=(200, 404),
    )
    if resp.status_code != 200:
        return None
    text = resp.text.strip()
    return text[:_MAX_DOC_CHARS] if text else None


async def enrich_candidates(
    candidates: Sequence[RankedCandidate],
    client: httpx.AsyncClient,
    *,
    github_token: str | None = None,
    hf_token: str | None = None,
    max_concurrency: int = 5,
) -> dict[str, str]:
    """Fetch bounded primary-source READMEs/model cards for shortlisted items only."""
    semaphore = asyncio.Semaphore(max_concurrency)
    results: dict[str, str] = {}

    async def _enrich_one(cand: RankedCandidate) -> None:
        key = cand.item.canonical_key
        async with semaphore:
            try:
                if key.startswith("github:"):
                    full_name = str(
                        cand.item.metadata.get("full_name") or key.removeprefix("github:")
                    )
                    doc = await _fetch_github_readme(client, full_name, github_token=github_token)
                elif key.startswith("huggingface:"):
                    doc = await _fetch_huggingface_card(client, key, hf_token=hf_token)
                else:
                    doc = None
                if doc:
                    results[key] = doc
            except Exception as exc:
                logger.debug("Optional enrichment skipped for %s: %s", key, exc)

    await asyncio.gather(*(_enrich_one(c) for c in candidates))
    logger.info(
        "Enriched primary documentation for %d/%d candidates",
        len(results),
        len(candidates),
    )
    return results
