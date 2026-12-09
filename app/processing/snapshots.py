"""Snapshot persistence and historical traction growth calculations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.database.client import DatabaseClient
from app.database.repositories import TechnologyRepository
from app.models.technology import (
    CollectedItem,
    ItemSnapshot,
    SourceObservation,
    TechnologyItem,
)
from app.processing.categorization import enrich_item_classification
from app.processing.deduplication import DeduplicationResult, deduplicate_items
from app.processing.normalizer import (
    normalize_items,
    to_item_snapshot,
    to_source_observation,
)


@dataclass(frozen=True)
class PersistenceSummary:
    """Counts of persisted discovery records."""

    items_upserted: int
    observations_saved: int
    snapshots_saved: int
    merged_duplicates: int = 0


class MetricGrowth(BaseModel):
    """Historical traction deltas computed from stored item_snapshots."""

    technology_item_id: UUID
    latest_captured_at: datetime
    baseline_captured_at: datetime | None = None
    current_stars: int | None = None
    stars_delta: int | None = None
    stars_growth_pct: float | None = None
    current_forks: int | None = None
    forks_delta: int | None = None
    current_downloads: int | None = None
    downloads_delta: int | None = None
    downloads_growth_pct: float | None = None
    current_likes: int | None = None
    likes_delta: int | None = None


def _compute_delta(current: int | None, baseline: int | None) -> int | None:
    if current is None or baseline is None:
        return None
    return current - baseline


def _compute_growth_pct(current: int | None, baseline: int | None) -> float | None:
    if current is None or baseline is None or baseline <= 0:
        return None
    return round(((current - baseline) / baseline) * 100.0, 2)


def compute_metric_growth(
    snapshots: Sequence[ItemSnapshot],
    *,
    min_baseline_gap_hours: float = 1.0,
) -> MetricGrowth | None:
    """Compare the newest snapshot against an earlier baseline snapshot."""
    if not snapshots:
        return None

    ordered = sorted(snapshots, key=lambda s: s.captured_at, reverse=True)
    latest = ordered[0]

    baseline: ItemSnapshot | None = None
    if len(ordered) >= 2:
        min_gap_seconds = min_baseline_gap_hours * 3600.0
        for candidate in ordered[1:]:
            elapsed = (latest.captured_at - candidate.captured_at).total_seconds()
            if elapsed >= min_gap_seconds:
                baseline = candidate
                break
        if baseline is None:
            baseline = ordered[-1]

    return MetricGrowth(
        technology_item_id=latest.technology_item_id,
        latest_captured_at=latest.captured_at,
        baseline_captured_at=baseline.captured_at if baseline else None,
        current_stars=latest.stars,
        stars_delta=_compute_delta(latest.stars, baseline.stars if baseline else None),
        stars_growth_pct=_compute_growth_pct(latest.stars, baseline.stars if baseline else None),
        current_forks=latest.forks,
        forks_delta=_compute_delta(latest.forks, baseline.forks if baseline else None),
        current_downloads=latest.downloads,
        downloads_delta=_compute_delta(
            latest.downloads,
            baseline.downloads if baseline else None,
        ),
        downloads_growth_pct=_compute_growth_pct(
            latest.downloads,
            baseline.downloads if baseline else None,
        ),
        current_likes=latest.likes,
        likes_delta=_compute_delta(latest.likes, baseline.likes if baseline else None),
    )


def compute_growth_by_item(
    snapshots_by_item: dict[UUID, Sequence[ItemSnapshot]],
    *,
    min_baseline_gap_hours: float = 1.0,
) -> dict[UUID, MetricGrowth]:
    """Compute historical metric growth across a mapping of item snapshots."""
    growth_map: dict[UUID, MetricGrowth] = {}
    for item_id, snaps in snapshots_by_item.items():
        growth = compute_metric_growth(snaps, min_baseline_gap_hours=min_baseline_gap_hours)
        if growth is not None:
            growth_map[item_id] = growth
    return growth_map


def _merge_snapshots(existing: ItemSnapshot, incoming: ItemSnapshot) -> ItemSnapshot:
    return existing.model_copy(
        update={
            "stars": existing.stars if existing.stars is not None else incoming.stars,
            "forks": existing.forks if existing.forks is not None else incoming.forks,
            "downloads": (
                existing.downloads if existing.downloads is not None else incoming.downloads
            ),
            "likes": existing.likes if existing.likes is not None else incoming.likes,
        }
    )


async def persist_collected_items(
    db: DatabaseClient,
    repo: TechnologyRepository,
    items: Sequence[CollectedItem],
    *,
    existing_items: Sequence[TechnologyItem] = (),
    dedup_result: DeduplicationResult | None = None,
    now: datetime | None = None,
) -> PersistenceSummary:
    """Deduplicate, categorize, and persist items, observations, and snapshots atomically."""
    if dedup_result is None:
        normalized = normalize_items(items)
        if not normalized:
            return PersistenceSummary(items_upserted=0, observations_saved=0, snapshots_saved=0)
        dedup_result = deduplicate_items(normalized, existing_items=existing_items)

    # Keep only entities that had at least one new observation from this batch
    active_entities = [ent for ent in dedup_result.entities if ent.observations]
    if not active_entities:
        return PersistenceSummary(
            items_upserted=0,
            observations_saved=0,
            snapshots_saved=0,
            merged_duplicates=dedup_result.total_merges,
        )

    candidate_urls = [
        str(ent.item.canonical_url) for ent in active_entities if ent.item.canonical_url is not None
    ]

    async with db.transaction() as conn:
        existing_key_by_url = await repo.get_keys_by_canonical_urls(candidate_urls, conn=conn)

        tech_by_key: dict[str, TechnologyItem] = {}
        entity_keys: list[tuple[str, list[CollectedItem]]] = []

        for entity in active_entities:
            tech = entity.item
            url_str = str(tech.canonical_url) if tech.canonical_url is not None else None
            resolved_key = (
                existing_key_by_url[url_str]
                if url_str and url_str in existing_key_by_url
                else tech.canonical_key
            )
            if resolved_key != tech.canonical_key:
                tech = tech.model_copy(update={"canonical_key": resolved_key})

            source_names = sorted({obs.source_name for obs in entity.observations})
            tech = enrich_item_classification(tech, source_names=source_names, now=now)
            tech_by_key[resolved_key] = tech
            entity_keys.append((resolved_key, entity.observations))

        id_by_key = await repo.upsert_technologies_batch(
            list(tech_by_key.values()),
            conn=conn,
        )

        obs_by_ext: dict[tuple[str, str], SourceObservation] = {}
        obs_without_ext: list[SourceObservation] = []
        snapshots_by_item_id: dict[UUID, ItemSnapshot] = {}

        for key, observations in entity_keys:
            item_id = id_by_key.get(key)
            if item_id is None:
                continue

            for obs_item in observations:
                observation = to_source_observation(obs_item, item_id)
                if observation.external_id is not None:
                    obs_by_ext[(observation.source_name, observation.external_id)] = observation
                else:
                    obs_without_ext.append(observation)

                snapshot = to_item_snapshot(obs_item, item_id)
                if snapshot is not None:
                    if item_id in snapshots_by_item_id:
                        snapshots_by_item_id[item_id] = _merge_snapshots(
                            snapshots_by_item_id[item_id],
                            snapshot,
                        )
                    else:
                        snapshots_by_item_id[item_id] = snapshot

        all_observations = [*obs_by_ext.values(), *obs_without_ext]
        observations_saved = await repo.add_observations_batch(all_observations, conn=conn)
        snapshots_saved = await repo.add_snapshots_batch(
            list(snapshots_by_item_id.values()),
            conn=conn,
        )

    return PersistenceSummary(
        items_upserted=len(tech_by_key),
        observations_saved=observations_saved,
        snapshots_saved=snapshots_saved,
        merged_duplicates=dedup_result.total_merges,
    )
