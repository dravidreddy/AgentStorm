"""Asynchronous PostgreSQL database client using asyncpg."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import asyncpg

from app.utils.logging import redact_database_url

logger = logging.getLogger(__name__)


class DatabaseError(RuntimeError):
    """Raised on PostgreSQL connection, transaction, or query failures."""


class DatabaseClient:
    """Manages an asyncpg connection pool and safe transaction scopes."""

    def __init__(
        self,
        dsn: str,
        *,
        min_size: int = 1,
        max_size: int = 5,
        command_timeout: float = 30.0,
        statement_cache_size: int = 0,
    ) -> None:
        if not dsn or not dsn.strip():
            raise ValueError("Database DSN must not be empty.")
        self._dsn = dsn.strip()
        self._redacted_dsn = redact_database_url(self._dsn)
        self._min_size = min_size
        self._max_size = max_size
        self._command_timeout = command_timeout
        self._statement_cache_size = statement_cache_size
        self._pool: asyncpg.Pool | None = None

    @property
    def redacted_dsn(self) -> str:
        """Return the DSN with credentials masked for safe logging."""
        return self._redacted_dsn

    @property
    def is_connected(self) -> bool:
        """Return True if an active connection pool has been initialized."""
        return self._pool is not None

    @property
    def pool(self) -> asyncpg.Pool:
        """Return the active connection pool or raise DatabaseError."""
        if self._pool is None:
            raise DatabaseError("DatabaseClient is not connected. Call connect() first.")
        return self._pool

    async def connect(self) -> None:
        """Initialize the asyncpg connection pool if not already open."""
        if self._pool is not None:
            return
        try:
            logger.info("Connecting to PostgreSQL at %s", self._redacted_dsn)
            self._pool = await asyncpg.create_pool(
                dsn=self._dsn,
                min_size=self._min_size,
                max_size=self._max_size,
                command_timeout=self._command_timeout,
                statement_cache_size=self._statement_cache_size,
            )
        except Exception as exc:
            raise DatabaseError(
                f"Failed to connect to PostgreSQL ({self._redacted_dsn}): {type(exc).__name__}"
            ) from exc

    async def close(self) -> None:
        """Close the connection pool cleanly."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
            logger.info("Closed PostgreSQL connection pool (%s)", self._redacted_dsn)

    async def __aenter__(self) -> DatabaseClient:
        await self.connect()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Any]:
        """Acquire a pooled connection."""
        async with self.pool.acquire() as conn:
            yield conn

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Any]:
        """Acquire a connection and wrap operations in an atomic transaction."""
        async with self.pool.acquire() as conn, conn.transaction():
            yield conn

    async def health_check(self) -> bool:
        """Verify database connectivity by executing SELECT 1."""
        async with self.connection() as conn:
            value = await conn.fetchval("SELECT 1")
            return value == 1
