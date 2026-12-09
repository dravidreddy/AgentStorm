"""Two-stage deduplication and entity resolution for discovered technologies."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from app.models.technology import CollectedItem, TechnologyItem
from app.processing.normalizer import derive_canonical_key, normalize_url, to_technology_item

_PREFIX_RE = re.compile(
    r"^(?:show hn:|ask hn:|launch hn:|tell hn:|\[\d{4}\.\d{4,5}(?:v\d+)?\])\s*",
    re.IGNORECASE,
)
_VERSION_SUFFIX_RE = re.compile(r"\bv?\d+(?:\.\d+){1,3}\b")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")

_SOURCE_PRIORITY: dict[str, int] = {
    "github": 5,
    "huggingface": 4,
    "arxiv": 4,
    "rss": 3,
    "hackernews": 1,
}


def normalize_title(title: str) -> str:
    """Normalize technology/article title for deterministic comparison."""
    cleaned = _PREFIX_RE.sub("", title.strip().lower())
    cleaned = _VERSION_SUFFIX_RE.sub(" ", cleaned)
    cleaned = _NON_ALNUM_RE.sub(" ", cleaned)
    return " ".join(cleaned.split())


def _canonical_key_priority(canonical_key: str) -> int:
    prefix = canonical_key.split(":", 1)[0].lower()
    return _SOURCE_PRIORITY.get(prefix, 2)


def _is_primary_artifact_key(canonical_key: str) -> bool:
    return canonical_key.startswith(("github:", "huggingface:", "arxiv:"))


def _title_tokens(normalized_title: str) -> set[str]:
    stop = {"a", "an", "the", "for", "with", "and", "or", "in", "on", "of", "to", "via"}
    return {t for t in normalized_title.split() if len(t) >= 2 and t not in stop}


def _are_titles_semantically_duplicate(
    title_a: str,
    title_b: str,
    *,
    author_a: str | None,
    author_b: str | None,
    key_a: str,
    key_b: str,
) -> bool:
    """Conservative Stage 2 fuzzy title matching without false positive merges."""
    # Never merge two distinct primary artifacts (two different repos, models, or arXiv papers)
    if _is_primary_artifact_key(key_a) and _is_primary_artifact_key(key_b) and key_a != key_b:
        return False

    norm_a = normalize_title(title_a)
    norm_b = normalize_title(title_b)
    if len(norm_a) < 6 or len(norm_b) < 6:
        return False
    if norm_a == norm_b:
        return True

    ratio = SequenceMatcher(None, norm_a, norm_b).ratio()
    if ratio >= 0.90:
        return True

    tokens_a = _title_tokens(norm_a)
    tokens_b = _title_tokens(norm_b)
    if not tokens_a or not tokens_b:
        return False

    intersection = len(tokens_a & tokens_b)
    union = len(tokens_a | tokens_b)
    jaccard = intersection / union if union else 0.0

    same_author = bool(
        author_a and author_b and author_a.strip().lower() == author_b.strip().lower()
    )
    if same_author and (ratio >= 0.78 or jaccard >= 0.65):
        return True

    return ratio >= 0.85 and jaccard >= 0.75 and intersection >= 3


def _merge_canonical_items(base: TechnologyItem, incoming: TechnologyItem) -> TechnologyItem:
    """Merge two representations of the same technology while keeping earliest dates."""
    prefer_incoming = _canonical_key_priority(incoming.canonical_key) > _canonical_key_priority(
        base.canonical_key
    )
    primary, secondary = (incoming, base) if prefer_incoming else (base, incoming)

    published_at = primary.published_at or secondary.published_at
    if primary.published_at and secondary.published_at:
        published_at = min(primary.published_at, secondary.published_at)

    existing_urls = list(primary.metadata.get("source_urls") or [])
    secondary_urls = list(secondary.metadata.get("source_urls") or [])
    for candidate_url in (primary.canonical_url, secondary.canonical_url):
        if candidate_url is not None:
            url_str = str(candidate_url)
            if url_str not in existing_urls:
                existing_urls.append(url_str)
    for url_str in secondary_urls:
        if url_str not in existing_urls:
            existing_urls.append(url_str)

    merged_metadata: dict[str, Any] = {
        **secondary.metadata,
        **primary.metadata,
        "source_urls": existing_urls,
    }

    return primary.model_copy(
        update={
            "id": primary.id or secondary.id,
            "canonical_url": primary.canonical_url or secondary.canonical_url,
            "description": primary.description or secondary.description,
            "first_seen_at": min(primary.first_seen_at, secondary.first_seen_at),
            "published_at": published_at,
            "author": primary.author or secondary.author,
            "tags": sorted(set(primary.tags) | set(secondary.tags)),
            "is_new_release": primary.is_new_release or secondary.is_new_release,
            "is_major_update": primary.is_major_update or secondary.is_major_update,
            "metadata": merged_metadata,
        }
    )


@dataclass
class DeduplicatedEntity:
    """A canonical technology item paired with all merged source observations."""

    item: TechnologyItem
    observations: list[CollectedItem] = field(default_factory=list)
    source_urls: list[str] = field(default_factory=list)

    def add_observation(self, obs: CollectedItem) -> None:
        self.observations.append(obs)
        for raw_url in (obs.source_url, obs.canonical_url):
            if raw_url is not None:
                norm = normalize_url(str(raw_url)) or str(raw_url)
                if norm not in self.source_urls:
                    self.source_urls.append(norm)
        self.item = self.item.model_copy(
            update={
                "metadata": {
                    **self.item.metadata,
                    "source_urls": list(self.source_urls),
                    "sources": sorted({o.source_name for o in self.observations}),
                }
            }
        )


@dataclass(frozen=True)
class DeduplicationResult:
    """Output summary of Stage 1 and Stage 2 deduplication."""

    entities: list[DeduplicatedEntity]
    exact_merges: int = 0
    fuzzy_merges: int = 0

    @property
    def total_merges(self) -> int:
        return self.exact_merges + self.fuzzy_merges


def deduplicate_items(
    items: Sequence[CollectedItem],
    *,
    existing_items: Sequence[TechnologyItem] = (),
    enable_fuzzy_matching: bool = True,
) -> DeduplicationResult:
    """Deduplicate collected items against existing records and each other."""
    entities: list[DeduplicatedEntity] = []
    by_key: dict[str, DeduplicatedEntity] = {}
    by_url: dict[str, DeduplicatedEntity] = {}
    by_norm_title: dict[str, list[DeduplicatedEntity]] = {}

    for existing in existing_items:
        entity = DeduplicatedEntity(item=existing)
        entities.append(entity)
        by_key[existing.canonical_key] = entity
        if existing.canonical_url is not None:
            norm = normalize_url(str(existing.canonical_url))
            if norm:
                by_url[norm] = entity
        norm_title = normalize_title(existing.title)
        if norm_title:
            by_norm_title.setdefault(norm_title, []).append(entity)

    exact_merges = 0
    fuzzy_merges = 0

    def _register_entity_indexes(ent: DeduplicatedEntity) -> None:
        by_key[ent.item.canonical_key] = ent
        if ent.item.canonical_url is not None:
            norm = normalize_url(str(ent.item.canonical_url))
            if norm:
                by_url[norm] = ent
        for url in ent.source_urls:
            by_url[url] = ent
        norm_title = normalize_title(ent.item.title)
        if norm_title:
            bucket = by_norm_title.setdefault(norm_title, [])
            if ent not in bucket:
                bucket.append(ent)

    for raw_item in items:
        candidate_key = derive_canonical_key(raw_item)
        candidate_tech = to_technology_item(raw_item)
        candidate_urls = [
            u
            for u in (
                normalize_url(str(raw_item.canonical_url)) if raw_item.canonical_url else None,
                normalize_url(str(raw_item.source_url)),
            )
            if u
        ]

        # Stage 1: Exact canonical key or normalized URL match
        target_entity = by_key.get(candidate_key)
        if target_entity is None:
            for url in candidate_urls:
                if url in by_url:
                    target_entity = by_url[url]
                    break

        if target_entity is not None:
            exact_merges += 1
            target_entity.item = _merge_canonical_items(target_entity.item, candidate_tech)
            target_entity.add_observation(raw_item)
            _register_entity_indexes(target_entity)
            continue

        # Stage 2: Conservative semantic/title matching
        if enable_fuzzy_matching:
            norm_title = normalize_title(raw_item.title)
            candidates = list(by_norm_title.get(norm_title, []))
            if not candidates:
                candidates = entities

            for existing_entity in candidates:
                if _are_titles_semantically_duplicate(
                    existing_entity.item.title,
                    raw_item.title,
                    author_a=existing_entity.item.author,
                    author_b=raw_item.author,
                    key_a=existing_entity.item.canonical_key,
                    key_b=candidate_key,
                ):
                    target_entity = existing_entity
                    break

        if target_entity is not None:
            fuzzy_merges += 1
            target_entity.item = _merge_canonical_items(target_entity.item, candidate_tech)
            target_entity.add_observation(raw_item)
            _register_entity_indexes(target_entity)
            continue

        # New distinct entity
        new_entity = DeduplicatedEntity(item=candidate_tech)
        new_entity.add_observation(raw_item)
        entities.append(new_entity)
        _register_entity_indexes(new_entity)

    return DeduplicationResult(
        entities=entities,
        exact_merges=exact_merges,
        fuzzy_merges=fuzzy_merges,
    )
