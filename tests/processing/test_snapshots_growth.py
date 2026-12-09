"""Unit tests for historical snapshot growth calculations."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.models import ItemSnapshot
from app.processing import compute_growth_by_item, compute_metric_growth


def test_compute_metric_growth_calculates_deltas_and_percentages() -> None:
    item_id = uuid4()
    t0 = datetime(2026, 12, 8, 2, 0, tzinfo=UTC)
    t1 = t0 + timedelta(hours=24)

    older = ItemSnapshot(
        technology_item_id=item_id,
        captured_at=t0,
        stars=200,
        forks=20,
        downloads=1000,
        likes=10,
    )
    newer = ItemSnapshot(
        technology_item_id=item_id,
        captured_at=t1,
        stars=250,
        forks=25,
        downloads=1500,
        likes=18,
    )

    growth = compute_metric_growth([older, newer])
    assert growth is not None
    assert growth.baseline_captured_at == t0
    assert growth.latest_captured_at == t1
    assert growth.stars_delta == 50
    assert growth.stars_growth_pct == pytest.approx(25.0)
    assert growth.forks_delta == 5
    assert growth.downloads_delta == 500
    assert growth.downloads_growth_pct == pytest.approx(50.0)
    assert growth.likes_delta == 8


def test_compute_metric_growth_preserves_none_and_handles_zero_baseline() -> None:
    item_id = uuid4()
    t0 = datetime(2026, 12, 8, 2, 0, tzinfo=UTC)
    t1 = t0 + timedelta(hours=6)

    older = ItemSnapshot(technology_item_id=item_id, captured_at=t0, stars=0, downloads=None)
    newer = ItemSnapshot(technology_item_id=item_id, captured_at=t1, stars=35, downloads=500)

    growth_map = compute_growth_by_item({item_id: [newer, older]})
    growth = growth_map[item_id]
    assert growth.stars_delta == 35
    assert growth.stars_growth_pct is None  # baseline=0 avoids ZeroDivisionError
    assert growth.downloads_delta is None  # missing baseline stays None
    assert growth.current_downloads == 500


def test_compute_metric_growth_single_snapshot_returns_no_deltas() -> None:
    item_id = uuid4()
    only = ItemSnapshot(
        technology_item_id=item_id,
        captured_at=datetime(2026, 12, 9, 2, 0, tzinfo=UTC),
        stars=100,
    )
    growth = compute_metric_growth([only])
    assert growth is not None
    assert growth.baseline_captured_at is None
    assert growth.stars_delta is None
    assert growth.current_stars == 100
