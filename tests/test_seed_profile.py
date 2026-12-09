"""Tests for scripts/seed_profile.py."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.config import Settings, load_app_config
from app.database import DatabaseClient, discover_migrations
from scripts.seed_profile import seed_profile
from tests.test_database import FakeConnection, FakePool


async def test_seed_profile_fails_when_user_email_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("USER_EMAIL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(
        "scripts.seed_profile.load_app_config",
        lambda: load_app_config(Settings(_env_file=None)),
    )
    assert await seed_profile() == 1


async def test_seed_profile_upserts_user_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = FakeConnection()
    db = DatabaseClient("postgresql://postgres:secret@localhost:5432/agentstorm")
    db._pool = FakePool(conn)  # type: ignore[assignment]

    checksum = discover_migrations()[0].checksum
    conn.fetch_responses.append([{"version": "001_initial_schema.sql", "checksum": checksum}])
    now = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    conn.fetchrow_responses.append(
        {
            "id": uuid4(),
            "interests": '["agentic_ai"]',
            "preferred_categories": '["model"]',
            "projects": '[{"name": "CreatorIQ", "description": null, "technologies": ["llm"]}]',
            "preferred_depth": "technical",
            "excluded_topics": "[]",
            "timezone": "Asia/Kolkata",
            "email": "me@example.com",
            "created_at": now,
            "updated_at": now,
        }
    )

    cfg = load_app_config(
        Settings(
            _env_file=None,
            database_url="postgresql://postgres:secret@localhost:5432/agentstorm",
            user_email="me@example.com",
        )
    )
    monkeypatch.setattr("scripts.seed_profile.load_app_config", lambda: cfg)
    monkeypatch.setattr("scripts.seed_profile.create_database_client", lambda _: db)

    assert await seed_profile(migrate=True) == 0
