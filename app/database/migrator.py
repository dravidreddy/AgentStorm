"""Idempotent SQL migration runner with SHA-256 checksum verification."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path

from app.database.client import DatabaseClient

logger = logging.getLogger(__name__)

DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
_MIGRATION_LOCK_KEY = 4281904123


class MigrationError(RuntimeError):
    """Raised when a migration file is invalid or altered after application."""


@dataclass(frozen=True)
class MigrationFile:
    """Discovered SQL migration file and its integrity digest."""

    version: str
    path: Path
    sql: str
    checksum: str


def discover_migrations(migrations_dir: Path = DEFAULT_MIGRATIONS_DIR) -> list[MigrationFile]:
    """Load and sort all .sql files from the migrations directory."""
    if not migrations_dir.exists():
        raise MigrationError(f"Migrations directory does not exist: {migrations_dir}")

    files = sorted(migrations_dir.glob("*.sql"), key=lambda p: p.name)
    discovered: list[MigrationFile] = []
    for file_path in files:
        sql = file_path.read_text(encoding="utf-8")
        if not sql.strip():
            raise MigrationError(f"Migration file is empty: {file_path}")
        checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
        discovered.append(
            MigrationFile(
                version=file_path.name,
                path=file_path,
                sql=sql,
                checksum=checksum,
            )
        )
    return discovered


async def apply_migrations(
    db: DatabaseClient,
    migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
) -> list[str]:
    """Apply all pending SQL migrations transactionally and return applied versions."""
    migrations = discover_migrations(migrations_dir)
    if not migrations:
        return []

    applied_now: list[str] = []
    async with db.transaction() as conn:
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _MIGRATION_LOCK_KEY)
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                checksum TEXT NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )

        rows = await conn.fetch("SELECT version, checksum FROM schema_migrations")
        existing = {row["version"]: row["checksum"] for row in rows}

        for migration in migrations:
            if migration.version in existing:
                if existing[migration.version] != migration.checksum:
                    raise MigrationError(
                        f"Checksum mismatch for already-applied migration '{migration.version}'. "
                        "Create a new migration file instead of modifying an applied one."
                    )
                continue

            logger.info("Applying database migration %s", migration.version)
            await conn.execute(migration.sql)
            await conn.execute(
                "INSERT INTO schema_migrations (version, checksum) VALUES ($1, $2)",
                migration.version,
                migration.checksum,
            )
            applied_now.append(migration.version)

    return applied_now
