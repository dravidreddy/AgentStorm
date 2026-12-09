"""Live Supabase PostgreSQL integration tests (skipped if DATABASE_URL is unset)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.config import Settings, load_app_config
from app.database import (
    TechnologyRepository,
    UserProfileRepository,
    apply_migrations,
)
from app.main import create_database_client
from app.models import (
    Category,
    ItemSnapshot,
    ProjectProfile,
    SourceObservation,
    TechnologyItem,
    UserProfile,
)


@pytest.mark.integration
async def test_supabase_roundtrip_and_migrations() -> None:
    settings = Settings()
    if settings.database_url is None:
        pytest.skip("DATABASE_URL not configured; skipping live Supabase PostgreSQL test.")

    config = load_app_config(settings)
    db = create_database_client(config)
    unique_suffix = uuid4().hex[:12]
    test_item_id = None
    test_email = f"integration-test-{unique_suffix}@example.invalid"

    async with db:
        assert await db.health_check() is True
        await apply_migrations(db)

        tech_repo = TechnologyRepository(db)
        profile_repo = UserProfileRepository(db)
        now = datetime.now(UTC)

        try:
            item = await tech_repo.upsert_technology(
                TechnologyItem(
                    canonical_key=f"test:agentstorm-{unique_suffix}",
                    canonical_url=f"https://example.com/tech/{unique_suffix}",
                    title=f"Integration Test Tech {unique_suffix}",
                    description="Milestone 1 Supabase verification record",
                    category=Category.DEVELOPER_TOOL,
                    first_seen_at=now,
                    tags=["milestone-1", "test"],
                    metadata={"source": "integration_test"},
                )
            )
            test_item_id = item.id
            assert test_item_id is not None

            loaded_by_id = await tech_repo.get_by_id(test_item_id)
            loaded_by_url = await tech_repo.get_by_canonical_url(str(item.canonical_url))
            assert loaded_by_id is not None
            assert loaded_by_url is not None
            assert loaded_by_id.title == item.title

            obs = await tech_repo.add_observation(
                SourceObservation(
                    technology_item_id=test_item_id,
                    source_name="integration_test",
                    source_url=f"https://example.com/tech/{unique_suffix}",
                    external_id=unique_suffix,
                    observed_at=now,
                    source_metrics={"stars": 42},
                )
            )
            assert obs.technology_item_id == test_item_id

            snap = await tech_repo.add_snapshot(
                ItemSnapshot(
                    technology_item_id=test_item_id,
                    captured_at=now,
                    stars=42,
                    forks=5,
                )
            )
            latest = await tech_repo.get_latest_snapshot(test_item_id)
            assert latest is not None
            assert latest.id == snap.id
            assert latest.stars == 42

            profile = await profile_repo.upsert_profile(
                UserProfile(
                    interests=["agentic_ai"],
                    preferred_categories=[Category.DEVELOPER_TOOL],
                    projects=[ProjectProfile(name="AgentStorm", technologies=["python"])],
                    timezone="Asia/Kolkata",
                    email=test_email,
                )
            )
            loaded_profile = await profile_repo.get_by_email(test_email)
            assert loaded_profile is not None
            assert loaded_profile.id == profile.id
        finally:
            async with db.connection() as conn:
                if test_item_id is not None:
                    await conn.execute("DELETE FROM technology_items WHERE id = $1", test_item_id)
                await conn.execute("DELETE FROM user_profile WHERE email = $1", test_email)
