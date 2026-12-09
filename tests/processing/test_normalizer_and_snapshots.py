"""Unit tests for normalization, cross-source canonical keys, and snapshot persistence."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from app.database import DatabaseClient, TechnologyRepository
from app.models import Category, CollectedItem
from app.processing import (
    derive_canonical_key,
    normalize_items,
    normalize_url,
    persist_collected_items,
    to_item_snapshot,
    to_technology_item,
)
from tests.test_database import FakeConnection, FakePool


def test_normalize_url_strips_tracking_and_trailing_slash() -> None:
    raw = "HTTPS://GitHub.com:443/Acme/AgentStorm/?utm_source=hn&ref=front#readme"
    assert normalize_url(raw) == "https://github.com/Acme/AgentStorm"
    assert normalize_url("ftp://example.com/file") is None


def test_cross_source_canonical_key_matches_github_and_hn() -> None:
    now = datetime(2026, 12, 9, 5, 0, tzinfo=UTC)
    gh_item = CollectedItem(
        external_id="Acme/AgentStorm",
        title="AgentStorm",
        category=Category.AGENT_FRAMEWORK,
        source_name="github",
        source_url="https://github.com/Acme/AgentStorm",
        canonical_url="https://github.com/Acme/AgentStorm",
        discovered_at=now,
    )
    hn_item = CollectedItem(
        external_id="999",
        title="Show HN: AgentStorm",
        category=Category.AGENT_FRAMEWORK,
        source_name="hackernews",
        source_url="https://news.ycombinator.com/item?id=999",
        canonical_url="https://github.com/acme/agentstorm/?utm_source=hn",
        discovered_at=now,
    )
    assert derive_canonical_key(gh_item) == "github:acme/agentstorm"
    assert derive_canonical_key(hn_item) == "github:acme/agentstorm"


def test_to_item_snapshot_skips_when_all_metrics_missing() -> None:
    now = datetime(2026, 12, 9, 5, 0, tzinfo=UTC)
    item = CollectedItem(
        external_id="2612.00001",
        title="Research Paper",
        category=Category.RESEARCH,
        source_name="arxiv",
        source_url="https://arxiv.org/abs/2612.00001",
        discovered_at=now,
    )
    assert to_item_snapshot(item, uuid4()) is None


async def test_persist_collected_items_batches_and_preserves_multi_source_observations() -> None:
    conn = FakeConnection()
    db = DatabaseClient("postgresql://postgres:secret@localhost:5432/agentstorm")
    db._pool = FakePool(conn)  # type: ignore[assignment]
    repo = TechnologyRepository(db)

    now = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)
    item_id = uuid4()

    # 1) get_keys_by_canonical_urls -> [], 2) upsert_technologies_batch lookup -> rows
    conn.fetch_responses.extend(
        [
            [],
            [{"id": item_id, "canonical_key": "github:acme/tool"}],
        ]
    )

    items = normalize_items(
        [
            CollectedItem(
                external_id="acme/tool",
                title="  Acme   Tool  ",
                description="  Clean   description ",
                category=Category.DEVELOPER_TOOL,
                source_name="github",
                source_url="https://github.com/acme/tool/",
                canonical_url="https://github.com/acme/tool/",
                published_at=now,
                discovered_at=now,
                author="acme",
                github_stars=50,
                github_forks=4,
                tags=["MCP", " agent ", "mcp"],
                is_new_release=True,
                source_metrics={"stars": 50},
            ),
            CollectedItem(
                external_id="424242",
                title="Show HN: Acme Tool",
                category=Category.DEVELOPER_TOOL,
                source_name="hackernews",
                source_url="https://news.ycombinator.com/item?id=424242",
                canonical_url="https://github.com/acme/tool/?utm_source=hn",
                published_at=now,
                discovered_at=now,
                source_metrics={"score": 80},
            ),
        ]
    )
    tech = to_technology_item(items[0])
    assert tech.title == "Acme Tool"
    assert tech.tags == ["agent", "mcp"]

    summary = await persist_collected_items(db, repo, items)
    assert summary.items_upserted == 1
    assert summary.observations_saved == 2
    assert summary.snapshots_saved == 1
