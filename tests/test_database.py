"""Unit tests for database client, migrations, repositories, and bootstrap."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from app.config import Settings, load_app_config
from app.database import (
    DatabaseClient,
    DatabaseError,
    MigrationError,
    TechnologyRepository,
    UserProfileRepository,
    apply_migrations,
    discover_migrations,
)
from app.main import run_bootstrap
from app.models import (
    Category,
    ItemSnapshot,
    ProjectProfile,
    SourceObservation,
    TechnologyItem,
    TechnologyStatus,
    UserProfile,
)


class FakeConnection:
    """In-memory asyncpg connection test double."""

    def __init__(self) -> None:
        self.executed: list[tuple[str, tuple[Any, ...]]] = []
        self.fetch_responses: list[list[dict[str, Any]]] = []
        self.fetchrow_responses: list[dict[str, Any] | None] = []
        self.fetchval_responses: list[Any] = []

    @asynccontextmanager
    async def transaction(self):
        yield self

    async def execute(self, query: str, *args: Any) -> str:
        self.executed.append((query, args))
        return "OK"

    async def executemany(self, query: str, args_seq: list[tuple[Any, ...]]) -> None:
        for args in args_seq:
            self.executed.append((query, args))

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        self.executed.append((query, args))
        return self.fetch_responses.pop(0) if self.fetch_responses else []

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        self.executed.append((query, args))
        return self.fetchrow_responses.pop(0) if self.fetchrow_responses else None

    async def fetchval(self, query: str, *args: Any) -> Any:
        self.executed.append((query, args))
        return self.fetchval_responses.pop(0) if self.fetchval_responses else None


class FakePool:
    def __init__(self, conn: FakeConnection) -> None:
        self.conn = conn
        self.closed = False

    @asynccontextmanager
    async def acquire(self):
        yield self.conn

    async def close(self) -> None:
        self.closed = True


def _make_fake_db() -> tuple[DatabaseClient, FakeConnection]:
    conn = FakeConnection()
    client = DatabaseClient("postgresql://postgres:secret@localhost:5432/agentstorm")
    client._pool = FakePool(conn)  # type: ignore[assignment]
    return client, conn


def test_database_client_guards_and_redaction() -> None:
    with pytest.raises(ValueError):
        DatabaseClient("   ")

    client = DatabaseClient("postgresql://postgres:topsecret@localhost:5432/db")
    assert "topsecret" not in client.redacted_dsn
    assert not client.is_connected
    with pytest.raises(DatabaseError, match="not connected"):
        _ = client.pool


async def test_database_client_connect_masks_password_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fail_create_pool(**kwargs: Any) -> Any:
        raise OSError("boom topsecret")

    monkeypatch.setattr("app.database.client.asyncpg.create_pool", _fail_create_pool)
    client = DatabaseClient("postgresql://postgres:topsecret@localhost:5432/db")

    with pytest.raises(DatabaseError) as exc_info:
        await client.connect()
    assert "topsecret" not in str(exc_info.value)


async def test_database_client_health_check() -> None:
    db, conn = _make_fake_db()
    conn.fetchval_responses.append(1)
    assert await db.health_check() is True


def test_discover_initial_migration_exists_and_non_empty() -> None:
    migrations = discover_migrations()
    assert [m.version for m in migrations] == ["001_initial_schema.sql"]
    assert "CREATE TABLE IF NOT EXISTS technology_items" in migrations[0].sql


def test_discover_migrations_errors(tmp_path: Path) -> None:
    with pytest.raises(MigrationError, match="does not exist"):
        discover_migrations(tmp_path / "nonexistent")

    empty_sql = tmp_path / "001_empty.sql"
    empty_sql.write_text("   \n", encoding="utf-8")
    with pytest.raises(MigrationError, match="empty"):
        discover_migrations(tmp_path)


async def test_apply_migrations_applies_once_and_verifies_checksum(tmp_path: Path) -> None:
    mig_file = tmp_path / "001_test.sql"
    mig_file.write_text("CREATE TABLE demo (id INT);", encoding="utf-8")
    checksum = discover_migrations(tmp_path)[0].checksum

    db, conn = _make_fake_db()
    conn.fetch_responses.append([])  # schema_migrations empty on first run

    applied_first = await apply_migrations(db, migrations_dir=tmp_path)
    assert applied_first == ["001_test.sql"]

    # Second run sees matching checksum -> skips
    conn.fetch_responses.append([{"version": "001_test.sql", "checksum": checksum}])
    applied_second = await apply_migrations(db, migrations_dir=tmp_path)
    assert applied_second == []

    # Modified file after application -> fails loudly
    mig_file.write_text("CREATE TABLE demo (id BIGINT);", encoding="utf-8")
    conn.fetch_responses.append([{"version": "001_test.sql", "checksum": checksum}])
    with pytest.raises(MigrationError, match="Checksum mismatch"):
        await apply_migrations(db, migrations_dir=tmp_path)


async def test_technology_repository_roundtrip_with_fake_db() -> None:
    db, conn = _make_fake_db()
    repo = TechnologyRepository(db)

    now = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    item_id = uuid4()
    item = TechnologyItem(
        canonical_key="github:acme/storm",
        canonical_url="https://github.com/acme/storm",
        title="Storm Engine",
        description="Fast inference runtime",
        category=Category.INFRASTRUCTURE,
        first_seen_at=now,
        author="acme",
        tags=["inference", "llm"],
        is_new_release=True,
        metadata={"language": "Python"},
    )

    conn.fetchrow_responses.append(
        {
            "id": item_id,
            "canonical_key": item.canonical_key,
            "canonical_url": str(item.canonical_url),
            "title": item.title,
            "description": item.description,
            "category": item.category.value,
            "first_seen_at": now,
            "published_at": None,
            "status": TechnologyStatus.DISCOVERED.value,
            "author": "acme",
            "tags": '["inference", "llm"]',
            "is_new_release": True,
            "is_major_update": False,
            "metadata": '{"language": "Python"}',
            "updated_at": now,
        }
    )

    saved = await repo.upsert_technology(item)
    assert saved.id == item_id
    assert saved.tags == ["inference", "llm"]
    assert saved.metadata == {"language": "Python"}

    # Fetch by ID
    conn.fetchrow_responses.append(
        {
            "id": item_id,
            "canonical_key": item.canonical_key,
            "canonical_url": str(item.canonical_url),
            "title": item.title,
            "description": item.description,
            "category": item.category.value,
            "first_seen_at": now,
            "published_at": None,
            "status": TechnologyStatus.DISCOVERED.value,
            "author": "acme",
            "tags": ["inference", "llm"],
            "is_new_release": True,
            "is_major_update": False,
            "metadata": {"language": "Python"},
            "updated_at": now,
        }
    )
    fetched = await repo.get_by_id(item_id)
    assert fetched is not None
    assert fetched.canonical_key == "github:acme/storm"

    # Observation + Snapshot
    obs_id = uuid4()
    conn.fetchrow_responses.append(
        {
            "id": obs_id,
            "technology_item_id": item_id,
            "source_name": "github",
            "source_url": "https://github.com/acme/storm",
            "external_id": "acme/storm",
            "observed_at": now,
            "source_metrics": '{"stars": 150}',
        }
    )
    obs = await repo.add_observation(
        SourceObservation(
            technology_item_id=item_id,
            source_name="github",
            source_url="https://github.com/acme/storm",
            external_id="acme/storm",
            observed_at=now,
            source_metrics={"stars": 150},
        )
    )
    assert obs.id == obs_id
    assert obs.source_metrics == {"stars": 150}

    snap_id = uuid4()
    conn.fetchrow_responses.append(
        {
            "id": snap_id,
            "technology_item_id": item_id,
            "captured_at": now,
            "stars": 150,
            "forks": 12,
            "downloads": None,
            "likes": None,
        }
    )
    snap = await repo.add_snapshot(
        ItemSnapshot(technology_item_id=item_id, captured_at=now, stars=150, forks=12)
    )
    assert snap.id == snap_id
    assert snap.stars == 150
    assert snap.downloads is None


async def test_user_profile_repository_roundtrip_with_fake_db() -> None:
    db, conn = _make_fake_db()
    repo = UserProfileRepository(db)

    now = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    profile_id = uuid4()
    profile = UserProfile(
        interests=["agentic_ai", "mcp"],
        preferred_categories=[Category.AGENT_FRAMEWORK],
        projects=[ProjectProfile(name="Watchout AI", technologies=["multi_agent_systems"])],
        preferred_depth="technical",
        excluded_topics=["crypto"],
        timezone="Asia/Kolkata",
        email="user@example.com",
    )

    conn.fetchrow_responses.append(
        {
            "id": profile_id,
            "interests": '["agentic_ai", "mcp"]',
            "preferred_categories": '["agent_framework"]',
            "projects": (
                '[{"name": "Watchout AI", "description": null, '
                '"technologies": ["multi_agent_systems"]}]'
            ),
            "preferred_depth": "technical",
            "excluded_topics": '["crypto"]',
            "timezone": "Asia/Kolkata",
            "email": "user@example.com",
            "created_at": now,
            "updated_at": now,
        }
    )

    saved = await repo.upsert_profile(profile)
    assert saved.id == profile_id
    assert saved.projects[0].name == "Watchout AI"
    assert saved.preferred_categories == [Category.AGENT_FRAMEWORK]


async def test_run_bootstrap_config_only_and_mocked_db() -> None:
    config = load_app_config(Settings(_env_file=None))
    assert await run_bootstrap(config=config, config_only=True) == 0

    # Missing DATABASE_URL returns non-zero cleanly
    assert await run_bootstrap(config=config, config_only=False) == 1

    # Mocked healthy DB + migration check
    db, conn = _make_fake_db()
    conn.fetchval_responses.append(1)  # health_check
    checksum = discover_migrations()[0].checksum
    conn.fetch_responses.append([{"version": "001_initial_schema.sql", "checksum": checksum}])

    assert await run_bootstrap(config=config, db_client=db, migrate=True) == 0
