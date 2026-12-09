"""Data normalization, deduplication, categorization, and snapshot persistence."""

from app.processing.categorization import (
    DevelopmentType,
    assign_category,
    classify_development_type,
    enrich_item_classification,
)
from app.processing.deduplication import (
    DeduplicatedEntity,
    DeduplicationResult,
    deduplicate_items,
    normalize_title,
)
from app.processing.normalizer import (
    derive_canonical_key,
    normalize_items,
    normalize_url,
    to_item_snapshot,
    to_source_observation,
    to_technology_item,
)
from app.processing.snapshots import (
    MetricGrowth,
    PersistenceSummary,
    compute_growth_by_item,
    compute_metric_growth,
    persist_collected_items,
)

__all__ = [
    "DeduplicatedEntity",
    "DeduplicationResult",
    "DevelopmentType",
    "MetricGrowth",
    "PersistenceSummary",
    "assign_category",
    "classify_development_type",
    "compute_growth_by_item",
    "compute_metric_growth",
    "deduplicate_items",
    "derive_canonical_key",
    "enrich_item_classification",
    "normalize_items",
    "normalize_title",
    "normalize_url",
    "persist_collected_items",
    "to_item_snapshot",
    "to_source_observation",
    "to_technology_item",
]
