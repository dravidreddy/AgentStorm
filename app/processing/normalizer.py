"""Normalization from raw CollectedItem records to canonical DB models."""

from __future__ import annotations

import re
from collections.abc import Sequence
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID

from app.models.technology import (
    CollectedItem,
    ItemSnapshot,
    SourceObservation,
    TechnologyItem,
)

_TRACKING_PARAM_PREFIXES = ("utm_",)
_TRACKING_PARAM_NAMES = frozenset(
    {"ref", "ref_src", "source", "fbclid", "gclid", "mc_cid", "mc_eid"}
)
_ARXIV_PATH_RE = re.compile(r"^/(?:abs|pdf)/([^/]+?)(?:v\d+)?(?:\.pdf)?$", re.IGNORECASE)


def normalize_url(url: str | None) -> str | None:
    """Normalize HTTP/HTTPS URLs by stripping fragments, tracking params, and trailing slash."""
    if not url:
        return None
    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    if scheme not in {"http", "https"} or not netloc:
        return None

    if scheme == "https" and netloc.endswith(":443"):
        netloc = netloc[:-4]
    elif scheme == "http" and netloc.endswith(":80"):
        netloc = netloc[:-3]

    path = parsed.path.rstrip("/") or "/"
    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith(_TRACKING_PARAM_PREFIXES)
        and k.lower() not in _TRACKING_PARAM_NAMES
    ]
    query = urlencode(sorted(filtered_query))
    return urlunsplit((scheme, netloc, path, query, ""))


def _canonical_key_from_url(url: str | None) -> str | None:
    normalized = normalize_url(url)
    if not normalized:
        return None
    parsed = urlsplit(normalized)
    host = parsed.netloc.removeprefix("www.")
    parts = [p for p in parsed.path.split("/") if p]

    if host == "github.com" and len(parts) >= 2:
        owner, repo = parts[0].lower(), parts[1].removesuffix(".git").lower()
        return f"github:{owner}/{repo}"

    if host == "arxiv.org":
        match = _ARXIV_PATH_RE.match(parsed.path)
        if match:
            return f"arxiv:{match.group(1).lower()}"

    if host == "huggingface.co" and parts:
        if parts[0] == "datasets" and len(parts) >= 3:
            return f"huggingface:dataset:{parts[1].lower()}/{parts[2].lower()}"
        if parts[0] == "spaces" and len(parts) >= 3:
            return f"huggingface:space:{parts[1].lower()}/{parts[2].lower()}"
        if len(parts) >= 2 and parts[0] not in {"datasets", "spaces"}:
            return f"huggingface:model:{parts[0].lower()}/{parts[1].lower()}"

    return f"url:{normalized}"


def derive_canonical_key(item: CollectedItem) -> str:
    """Derive a stable cross-source canonical identifier."""
    if item.source_name == "github":
        return f"github:{item.external_id.strip().lower()}"
    if item.source_name == "huggingface":
        return f"huggingface:{item.external_id.strip().lower()}"
    if item.source_name == "arxiv":
        return f"arxiv:{item.external_id.strip().lower()}"

    if item.canonical_url is not None:
        from_canonical = _canonical_key_from_url(str(item.canonical_url))
        if from_canonical:
            return from_canonical

    from_source = _canonical_key_from_url(str(item.source_url))
    if from_source:
        return from_source

    return f"{item.source_name}:{item.external_id.strip()}"


def normalize_items(items: Sequence[CollectedItem]) -> list[CollectedItem]:
    """Normalize titles, descriptions, tags, and URLs across collected items."""
    normalized: list[CollectedItem] = []
    for item in items:
        clean_title = " ".join(item.title.split())
        if not clean_title:
            continue
        clean_desc = " ".join(item.description.split()) if item.description else None
        clean_tags = sorted({tag.strip().lower() for tag in item.tags if tag and tag.strip()})

        norm_canonical = normalize_url(
            str(item.canonical_url) if item.canonical_url is not None else None
        )
        norm_source = normalize_url(str(item.source_url)) or str(item.source_url)

        normalized.append(
            item.model_copy(
                update={
                    "title": clean_title,
                    "description": clean_desc or None,
                    "tags": clean_tags,
                    "source_url": norm_source,
                    "canonical_url": norm_canonical,
                }
            )
        )
    return normalized


def to_technology_item(item: CollectedItem) -> TechnologyItem:
    """Convert a normalized CollectedItem into a canonical TechnologyItem."""
    canonical_url = item.canonical_url or item.source_url
    return TechnologyItem(
        canonical_key=derive_canonical_key(item),
        canonical_url=canonical_url,
        title=item.title,
        description=item.description,
        category=item.category,
        first_seen_at=item.discovered_at,
        published_at=item.published_at,
        author=item.author,
        tags=item.tags,
        is_new_release=item.is_new_release,
        is_major_update=item.is_major_update,
        metadata=dict(item.metadata),
    )


def to_source_observation(item: CollectedItem, technology_item_id: UUID) -> SourceObservation:
    """Extract a SourceObservation linked to a persisted TechnologyItem."""
    return SourceObservation(
        technology_item_id=technology_item_id,
        source_name=item.source_name,
        source_url=item.source_url,
        external_id=item.external_id,
        observed_at=item.discovered_at,
        source_metrics=dict(item.source_metrics),
    )


def to_item_snapshot(item: CollectedItem, technology_item_id: UUID) -> ItemSnapshot | None:
    """Create an ItemSnapshot when numeric traction metrics exist; otherwise return None."""
    if (
        item.github_stars is None
        and item.github_forks is None
        and item.downloads is None
        and item.likes is None
    ):
        return None
    return ItemSnapshot(
        technology_item_id=technology_item_id,
        captured_at=item.discovered_at,
        stars=item.github_stars,
        forks=item.github_forks,
        downloads=item.downloads,
        likes=item.likes,
    )
