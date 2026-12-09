"""Repository layer isolating PostgreSQL persistence from business logic."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any
from uuid import UUID

from app.database.client import DatabaseClient
from app.models.briefing import DailyBriefing, DeliveryStatus, ExecutionRecord, LLMUsageRecord
from app.models.profile import ProjectProfile, UserProfile
from app.models.technology import (
    Category,
    ItemSnapshot,
    SourceObservation,
    TechnologyItem,
    TechnologyStatus,
)


def _decode_json(value: Any, default: Any) -> Any:
    """Decode JSON/JSONB column values returned as str or native Python objects."""
    if value is None:
        return default
    if isinstance(value, str):
        return json.loads(value)
    return value


class TechnologyRepository:
    """CRUD and metric persistence for canonical technology records."""

    _UPSERT_TECH_SQL = """
            INSERT INTO technology_items (
                canonical_key,
                canonical_url,
                title,
                description,
                category,
                first_seen_at,
                published_at,
                status,
                author,
                tags,
                is_new_release,
                is_major_update,
                metadata
            )
            VALUES (
                $1, $2, $3, $4, $5, $6, $7, $8, $9,
                $10::jsonb, $11, $12, $13::jsonb
            )
            ON CONFLICT (canonical_key) DO UPDATE SET
                canonical_url = COALESCE(technology_items.canonical_url, EXCLUDED.canonical_url),
                title = EXCLUDED.title,
                description = COALESCE(EXCLUDED.description, technology_items.description),
                category = EXCLUDED.category,
                first_seen_at = LEAST(technology_items.first_seen_at, EXCLUDED.first_seen_at),
                published_at = COALESCE(technology_items.published_at, EXCLUDED.published_at),
                author = COALESCE(EXCLUDED.author, technology_items.author),
                tags = CASE
                    WHEN jsonb_array_length(EXCLUDED.tags) > 0 THEN EXCLUDED.tags
                    ELSE technology_items.tags
                END,
                is_new_release = technology_items.is_new_release OR EXCLUDED.is_new_release,
                is_major_update = technology_items.is_major_update OR EXCLUDED.is_major_update,
                metadata = technology_items.metadata || EXCLUDED.metadata,
                updated_at = NOW()
    """

    _UPSERT_OBS_EXTERNAL_SQL = """
                INSERT INTO source_observations (
                    technology_item_id,
                    source_name,
                    source_url,
                    external_id,
                    observed_at,
                    source_metrics
                )
                VALUES ($1, $2, $3, $4, $5, $6::jsonb)
                ON CONFLICT (source_name, external_id)
                WHERE external_id IS NOT NULL
                DO UPDATE SET
                    technology_item_id = EXCLUDED.technology_item_id,
                    source_url = EXCLUDED.source_url,
                    observed_at = EXCLUDED.observed_at,
                    source_metrics = source_observations.source_metrics || EXCLUDED.source_metrics
    """

    _INSERT_OBS_SQL = """
                INSERT INTO source_observations (
                    technology_item_id,
                    source_name,
                    source_url,
                    external_id,
                    observed_at,
                    source_metrics
                )
                VALUES ($1, $2, $3, $4, $5, $6::jsonb)
    """

    _INSERT_SNAPSHOT_SQL = """
            INSERT INTO item_snapshots (
                technology_item_id,
                captured_at,
                stars,
                forks,
                downloads,
                likes
            )
            VALUES ($1, $2, $3, $4, $5, $6)
    """

    def __init__(self, db: DatabaseClient) -> None:
        self._db = db

    @staticmethod
    def _technology_args(item: TechnologyItem) -> tuple[Any, ...]:
        return (
            item.canonical_key,
            str(item.canonical_url) if item.canonical_url is not None else None,
            item.title,
            item.description,
            item.category.value,
            item.first_seen_at,
            item.published_at,
            item.status.value,
            item.author,
            json.dumps(item.tags),
            item.is_new_release,
            item.is_major_update,
            json.dumps(item.metadata),
        )

    @staticmethod
    def _observation_args(observation: SourceObservation) -> tuple[Any, ...]:
        return (
            observation.technology_item_id,
            observation.source_name,
            str(observation.source_url),
            observation.external_id,
            observation.observed_at,
            json.dumps(observation.source_metrics),
        )

    @staticmethod
    def _snapshot_args(snapshot: ItemSnapshot) -> tuple[Any, ...]:
        return (
            snapshot.technology_item_id,
            snapshot.captured_at,
            snapshot.stars,
            snapshot.forks,
            snapshot.downloads,
            snapshot.likes,
        )

    @staticmethod
    def _row_to_technology(row: Any) -> TechnologyItem:
        return TechnologyItem(
            id=row["id"],
            canonical_key=row["canonical_key"],
            canonical_url=row["canonical_url"],
            title=row["title"],
            description=row["description"],
            category=Category(row["category"]),
            first_seen_at=row["first_seen_at"],
            published_at=row["published_at"],
            status=TechnologyStatus(row["status"]),
            author=row["author"],
            tags=_decode_json(row["tags"], []),
            is_new_release=bool(row["is_new_release"]),
            is_major_update=bool(row["is_major_update"]),
            metadata=_decode_json(row["metadata"], {}),
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_observation(row: Any) -> SourceObservation:
        return SourceObservation(
            id=row["id"],
            technology_item_id=row["technology_item_id"],
            source_name=row["source_name"],
            source_url=row["source_url"],
            external_id=row["external_id"],
            observed_at=row["observed_at"],
            source_metrics=_decode_json(row["source_metrics"], {}),
        )

    @staticmethod
    def _row_to_snapshot(row: Any) -> ItemSnapshot:
        return ItemSnapshot(
            id=row["id"],
            technology_item_id=row["technology_item_id"],
            captured_at=row["captured_at"],
            stars=row["stars"],
            forks=row["forks"],
            downloads=row["downloads"],
            likes=row["likes"],
        )

    async def upsert_technology(
        self,
        item: TechnologyItem,
        conn: Any | None = None,
    ) -> TechnologyItem:
        """Insert or update a canonical technology item while preserving earliest discovery."""
        query = (
            self._UPSERT_TECH_SQL
            + """
            RETURNING
                id, canonical_key, canonical_url, title, description, category,
                first_seen_at, published_at, status, author, tags,
                is_new_release, is_major_update, metadata, updated_at
            """
        )
        args = self._technology_args(item)
        if conn is not None:
            row = await conn.fetchrow(query, *args)
            return self._row_to_technology(row)

        async with self._db.connection() as pooled_conn:
            row = await pooled_conn.fetchrow(query, *args)
            return self._row_to_technology(row)

    async def get_keys_by_canonical_urls(
        self,
        canonical_urls: Sequence[str],
        conn: Any | None = None,
    ) -> dict[str, str]:
        """Map existing canonical URLs to their stored canonical keys."""
        urls = list({u for u in canonical_urls if u})
        if not urls:
            return {}
        query = """
            SELECT canonical_url, canonical_key
            FROM technology_items
            WHERE canonical_url = ANY($1::text[])
        """
        if conn is not None:
            rows = await conn.fetch(query, urls)
        else:
            async with self._db.connection() as pooled_conn:
                rows = await pooled_conn.fetch(query, urls)
        return {row["canonical_url"]: row["canonical_key"] for row in rows}

    async def upsert_technologies_batch(
        self,
        items: Sequence[TechnologyItem],
        conn: Any | None = None,
    ) -> dict[str, UUID]:
        """Batch-upsert canonical technologies and return a canonical_key -> id map."""
        if not items:
            return {}
        args_list = [self._technology_args(item) for item in items]
        keys = [item.canonical_key for item in items]
        lookup_sql = """
            SELECT id, canonical_key
            FROM technology_items
            WHERE canonical_key = ANY($1::text[])
        """
        if conn is not None:
            await conn.executemany(self._UPSERT_TECH_SQL, args_list)
            rows = await conn.fetch(lookup_sql, keys)
        else:
            async with self._db.transaction() as tx_conn:
                await tx_conn.executemany(self._UPSERT_TECH_SQL, args_list)
                rows = await tx_conn.fetch(lookup_sql, keys)
        return {row["canonical_key"]: row["id"] for row in rows}

    async def get_by_id(
        self,
        item_id: UUID,
        conn: Any | None = None,
    ) -> TechnologyItem | None:
        """Fetch a technology item by primary key UUID."""
        query = """
            SELECT
                id, canonical_key, canonical_url, title, description, category,
                first_seen_at, published_at, status, author, tags,
                is_new_release, is_major_update, metadata, updated_at
            FROM technology_items
            WHERE id = $1
        """
        if conn is not None:
            row = await conn.fetchrow(query, item_id)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, item_id)
        return self._row_to_technology(row) if row is not None else None

    async def get_by_canonical_url(
        self,
        canonical_url: str,
        conn: Any | None = None,
    ) -> TechnologyItem | None:
        """Fetch a technology item by canonical URL."""
        query = """
            SELECT
                id, canonical_key, canonical_url, title, description, category,
                first_seen_at, published_at, status, author, tags,
                is_new_release, is_major_update, metadata, updated_at
            FROM technology_items
            WHERE canonical_url = $1
        """
        if conn is not None:
            row = await conn.fetchrow(query, canonical_url)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, canonical_url)
        return self._row_to_technology(row) if row is not None else None

    async def get_by_canonical_key(
        self,
        canonical_key: str,
        conn: Any | None = None,
    ) -> TechnologyItem | None:
        """Fetch a technology item by canonical key."""
        query = """
            SELECT
                id, canonical_key, canonical_url, title, description, category,
                first_seen_at, published_at, status, author, tags,
                is_new_release, is_major_update, metadata, updated_at
            FROM technology_items
            WHERE canonical_key = $1
        """
        if conn is not None:
            row = await conn.fetchrow(query, canonical_key)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, canonical_key)
        return self._row_to_technology(row) if row is not None else None

    async def list_recent(
        self,
        limit: int = 50,
        category: Category | None = None,
        conn: Any | None = None,
    ) -> list[TechnologyItem]:
        """List recent technology items ordered by first_seen_at descending."""
        if category is None:
            query = """
                SELECT
                    id, canonical_key, canonical_url, title, description, category,
                    first_seen_at, published_at, status, author, tags,
                    is_new_release, is_major_update, metadata, updated_at
                FROM technology_items
                ORDER BY first_seen_at DESC
                LIMIT $1
            """
            args: tuple[Any, ...] = (limit,)
        else:
            query = """
                SELECT
                    id, canonical_key, canonical_url, title, description, category,
                    first_seen_at, published_at, status, author, tags,
                    is_new_release, is_major_update, metadata, updated_at
                FROM technology_items
                WHERE category = $1
                ORDER BY first_seen_at DESC
                LIMIT $2
            """
            args = (category.value, limit)

        if conn is not None:
            rows = await conn.fetch(query, *args)
        else:
            async with self._db.connection() as pooled_conn:
                rows = await pooled_conn.fetch(query, *args)
        return [self._row_to_technology(row) for row in rows]

    async def add_observation(
        self,
        observation: SourceObservation,
        conn: Any | None = None,
    ) -> SourceObservation:
        """Persist a source observation without overwriting evidence from other sources."""
        base_sql = (
            self._UPSERT_OBS_EXTERNAL_SQL
            if observation.external_id is not None
            else self._INSERT_OBS_SQL
        )
        query = (
            base_sql
            + """
            RETURNING
                id, technology_item_id, source_name, source_url,
                external_id, observed_at, source_metrics
            """
        )
        args = self._observation_args(observation)
        if conn is not None:
            row = await conn.fetchrow(query, *args)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, *args)
        return self._row_to_observation(row)

    async def add_observations_batch(
        self,
        observations: Sequence[SourceObservation],
        conn: Any | None = None,
    ) -> int:
        """Persist a batch of source observations via pipelined executemany."""
        if not observations:
            return 0
        with_ext = [
            self._observation_args(obs)
            for obs in observations
            if obs.external_id is not None
        ]
        without_ext = [
            self._observation_args(obs)
            for obs in observations
            if obs.external_id is None
        ]

        async def _run(target_conn: Any) -> None:
            if with_ext:
                await target_conn.executemany(self._UPSERT_OBS_EXTERNAL_SQL, with_ext)
            if without_ext:
                await target_conn.executemany(self._INSERT_OBS_SQL, without_ext)

        if conn is not None:
            await _run(conn)
        else:
            async with self._db.transaction() as tx_conn:
                await _run(tx_conn)
        return len(observations)

    async def list_observations(
        self,
        technology_item_id: UUID,
        conn: Any | None = None,
    ) -> list[SourceObservation]:
        """List all recorded source observations for a canonical technology item."""
        query = """
            SELECT
                id, technology_item_id, source_name, source_url,
                external_id, observed_at, source_metrics
            FROM source_observations
            WHERE technology_item_id = $1
            ORDER BY observed_at DESC
        """
        if conn is not None:
            rows = await conn.fetch(query, technology_item_id)
        else:
            async with self._db.connection() as pooled_conn:
                rows = await pooled_conn.fetch(query, technology_item_id)
        return [self._row_to_observation(row) for row in rows]

    async def list_observations_for_items(
        self,
        item_ids: Sequence[UUID],
        conn: Any | None = None,
    ) -> dict[UUID, list[SourceObservation]]:
        """Batch-fetch observations keyed by technology_item_id."""
        ids = list(dict.fromkeys(item_ids))
        if not ids:
            return {}
        query = """
            SELECT
                id, technology_item_id, source_name, source_url,
                external_id, observed_at, source_metrics
            FROM source_observations
            WHERE technology_item_id = ANY($1::uuid[])
            ORDER BY observed_at DESC
        """
        if conn is not None:
            rows = await conn.fetch(query, ids)
        else:
            async with self._db.connection() as pooled_conn:
                rows = await pooled_conn.fetch(query, ids)

        grouped: dict[UUID, list[SourceObservation]] = {item_id: [] for item_id in ids}
        for row in rows:
            obs = self._row_to_observation(row)
            grouped.setdefault(obs.technology_item_id, []).append(obs)
        return grouped

    async def add_snapshot(
        self,
        snapshot: ItemSnapshot,
        conn: Any | None = None,
    ) -> ItemSnapshot:
        """Record a point-in-time traction snapshot for historical comparison."""
        query = (
            self._INSERT_SNAPSHOT_SQL
            + " RETURNING id, technology_item_id, captured_at, stars, forks, downloads, likes"
        )
        args = self._snapshot_args(snapshot)
        if conn is not None:
            row = await conn.fetchrow(query, *args)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, *args)
        return self._row_to_snapshot(row)

    async def add_snapshots_batch(
        self,
        snapshots: Sequence[ItemSnapshot],
        conn: Any | None = None,
    ) -> int:
        """Persist a batch of traction snapshots via pipelined executemany."""
        if not snapshots:
            return 0
        args_list = [self._snapshot_args(s) for s in snapshots]
        if conn is not None:
            await conn.executemany(self._INSERT_SNAPSHOT_SQL, args_list)
        else:
            async with self._db.transaction() as tx_conn:
                await tx_conn.executemany(self._INSERT_SNAPSHOT_SQL, args_list)
        return len(snapshots)

    async def get_latest_snapshot(
        self,
        technology_item_id: UUID,
        conn: Any | None = None,
    ) -> ItemSnapshot | None:
        """Return the most recent traction snapshot for a technology item."""
        query = """
            SELECT id, technology_item_id, captured_at, stars, forks, downloads, likes
            FROM item_snapshots
            WHERE technology_item_id = $1
            ORDER BY captured_at DESC
            LIMIT 1
        """
        if conn is not None:
            row = await conn.fetchrow(query, technology_item_id)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, technology_item_id)
        return self._row_to_snapshot(row) if row is not None else None

    async def get_snapshots_for_items(
        self,
        item_ids: Sequence[UUID],
        *,
        limit_per_item: int = 10,
        conn: Any | None = None,
    ) -> dict[UUID, list[ItemSnapshot]]:
        """Batch-fetch recent snapshots (newest first) keyed by technology_item_id."""
        ids = list(dict.fromkeys(item_ids))
        if not ids:
            return {}
        query = """
            SELECT id, technology_item_id, captured_at, stars, forks, downloads, likes
            FROM (
                SELECT
                    id, technology_item_id, captured_at, stars, forks, downloads, likes,
                    ROW_NUMBER() OVER (
                        PARTITION BY technology_item_id
                        ORDER BY captured_at DESC
                    ) AS rn
                FROM item_snapshots
                WHERE technology_item_id = ANY($1::uuid[])
            ) ranked
            WHERE rn <= $2
            ORDER BY technology_item_id, captured_at DESC
        """
        if conn is not None:
            rows = await conn.fetch(query, ids, limit_per_item)
        else:
            async with self._db.connection() as pooled_conn:
                rows = await pooled_conn.fetch(query, ids, limit_per_item)

        grouped: dict[UUID, list[ItemSnapshot]] = {item_id: [] for item_id in ids}
        for row in rows:
            snap = self._row_to_snapshot(row)
            grouped.setdefault(snap.technology_item_id, []).append(snap)
        return grouped


class UserProfileRepository:
    """Persistence for the user's interests, projects, and delivery preferences."""

    def __init__(self, db: DatabaseClient) -> None:
        self._db = db

    @staticmethod
    def _row_to_profile(row: Any) -> UserProfile:
        raw_categories = _decode_json(row["preferred_categories"], [])
        raw_projects = _decode_json(row["projects"], [])
        return UserProfile(
            id=row["id"],
            interests=_decode_json(row["interests"], []),
            preferred_categories=[Category(cat) for cat in raw_categories],
            projects=[ProjectProfile.model_validate(proj) for proj in raw_projects],
            preferred_depth=row["preferred_depth"],
            excluded_topics=_decode_json(row["excluded_topics"], []),
            timezone=row["timezone"],
            email=row["email"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def upsert_profile(
        self,
        profile: UserProfile,
        conn: Any | None = None,
    ) -> UserProfile:
        """Create or update a user profile keyed by email."""
        query = """
            INSERT INTO user_profile (
                interests,
                preferred_categories,
                projects,
                preferred_depth,
                excluded_topics,
                timezone,
                email
            )
            VALUES (
                $1::jsonb, $2::jsonb, $3::jsonb, $4, $5::jsonb, $6, $7
            )
            ON CONFLICT (email) DO UPDATE SET
                interests = EXCLUDED.interests,
                preferred_categories = EXCLUDED.preferred_categories,
                projects = EXCLUDED.projects,
                preferred_depth = EXCLUDED.preferred_depth,
                excluded_topics = EXCLUDED.excluded_topics,
                timezone = EXCLUDED.timezone,
                updated_at = NOW()
            RETURNING
                id, interests, preferred_categories, projects,
                preferred_depth, excluded_topics, timezone, email,
                created_at, updated_at
        """
        args = (
            json.dumps(profile.interests),
            json.dumps([cat.value for cat in profile.preferred_categories]),
            json.dumps([proj.model_dump(mode="json") for proj in profile.projects]),
            profile.preferred_depth,
            json.dumps(profile.excluded_topics),
            profile.timezone,
            profile.email,
        )
        if conn is not None:
            row = await conn.fetchrow(query, *args)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, *args)
        return self._row_to_profile(row)

    async def get_by_email(
        self,
        email: str,
        conn: Any | None = None,
    ) -> UserProfile | None:
        """Fetch a user profile by email address."""
        query = """
            SELECT
                id, interests, preferred_categories, projects,
                preferred_depth, excluded_topics, timezone, email,
                created_at, updated_at
            FROM user_profile
            WHERE email = $1
        """
        if conn is not None:
            row = await conn.fetchrow(query, email)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, email)
        return self._row_to_profile(row) if row is not None else None

    async def get_primary_profile(self, conn: Any | None = None) -> UserProfile | None:
        """Fetch the earliest configured profile for single-user Version 1 operation."""
        query = """
            SELECT
                id, interests, preferred_categories, projects,
                preferred_depth, excluded_topics, timezone, email,
                created_at, updated_at
            FROM user_profile
            ORDER BY created_at ASC
            LIMIT 1
        """
        if conn is not None:
            row = await conn.fetchrow(query)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query)
        return self._row_to_profile(row) if row is not None else None


class ExecutionRepository:
    """Persistence for pipeline execution audit logs, LLM cost records, and item statuses."""

    def __init__(self, db: DatabaseClient) -> None:
        self._db = db

    async def start_execution(
        self,
        record: ExecutionRecord,
        conn: Any | None = None,
    ) -> None:
        """Insert a running execution record."""
        query = """
            INSERT INTO execution_records (
                execution_id, started_at, status, items_collected, items_selected,
                total_cost_usd, error_summary, metadata
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb)
            ON CONFLICT (execution_id) DO NOTHING
        """
        args = (
            record.execution_id,
            record.started_at,
            record.status,
            record.items_collected,
            record.items_selected,
            record.total_cost_usd,
            record.error_summary,
            json.dumps(record.metadata),
        )
        if conn is not None:
            await conn.execute(query, *args)
        else:
            async with self._db.connection() as pooled_conn:
                await pooled_conn.execute(query, *args)

    async def finish_execution(
        self,
        record: ExecutionRecord,
        conn: Any | None = None,
    ) -> None:
        """Update execution completion status, counts, and total LLM cost."""
        query = """
            UPDATE execution_records
            SET finished_at = $2,
                status = $3,
                items_collected = $4,
                items_selected = $5,
                total_cost_usd = $6,
                error_summary = $7,
                metadata = execution_records.metadata || $8::jsonb
            WHERE execution_id = $1
        """
        args = (
            record.execution_id,
            record.finished_at,
            record.status,
            record.items_collected,
            record.items_selected,
            record.total_cost_usd,
            record.error_summary,
            json.dumps(record.metadata),
        )
        if conn is not None:
            await conn.execute(query, *args)
        else:
            async with self._db.connection() as pooled_conn:
                await pooled_conn.execute(query, *args)

    async def record_llm_usage_batch(
        self,
        records: Sequence[LLMUsageRecord],
        conn: Any | None = None,
    ) -> int:
        """Persist LLM token and cost telemetry rows."""
        if not records:
            return 0
        query = """
            INSERT INTO llm_usage (
                execution_id, stage, provider, model_name, input_tokens,
                output_tokens, estimated_cost_usd, duration_ms, status,
                error_message, created_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
        """
        args_list = [
            (
                r.execution_id,
                r.stage,
                r.provider,
                r.model_name,
                r.input_tokens,
                r.output_tokens,
                r.estimated_cost_usd,
                r.duration_ms,
                r.status,
                r.error_message,
                r.created_at,
            )
            for r in records
        ]
        if conn is not None:
            await conn.executemany(query, args_list)
        else:
            async with self._db.transaction() as tx_conn:
                await tx_conn.executemany(query, args_list)
        return len(records)

    async def update_technology_statuses(
        self,
        item_ids: Sequence[UUID],
        status: TechnologyStatus,
        conn: Any | None = None,
    ) -> None:
        """Batch-update lifecycle status on researched or briefed technologies."""
        ids = list(dict.fromkeys(item_ids))
        if not ids:
            return
        query = """
            UPDATE technology_items
            SET status = $2, updated_at = NOW()
            WHERE id = ANY($1::uuid[])
        """
        if conn is not None:
            await conn.execute(query, ids, status.value)
        else:
            async with self._db.connection() as pooled_conn:
                await pooled_conn.execute(query, ids, status.value)


class BriefingRepository:
    """Persistence and idempotent state transitions for daily briefings and delivery attempts."""

    _SELECT_COLS = """
        id, user_id, briefing_date, idempotency_key, content_html, content_text,
        selected_item_ids, status, provider_message_id, error_message,
        sent_at, execution_id, created_at, updated_at
    """

    def __init__(self, db: DatabaseClient) -> None:
        self._db = db

    @staticmethod
    def _row_to_briefing(row: Any) -> DailyBriefing:
        raw_ids = _decode_json(row["selected_item_ids"], [])
        return DailyBriefing(
            id=row["id"],
            user_id=row["user_id"],
            briefing_date=row["briefing_date"],
            idempotency_key=row["idempotency_key"],
            content_html=row["content_html"],
            content_text=row["content_text"],
            selected_item_ids=[UUID(str(val)) for val in raw_ids],
            status=DeliveryStatus(row["status"]),
            provider_message_id=row["provider_message_id"],
            error_message=row["error_message"],
            sent_at=row["sent_at"],
            execution_id=row["execution_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def get_by_date(
        self,
        briefing_date: date,
        conn: Any | None = None,
    ) -> DailyBriefing | None:
        """Fetch a briefing record by briefing_date."""
        query = f"SELECT {self._SELECT_COLS} FROM daily_briefings WHERE briefing_date = $1"
        if conn is not None:
            row = await conn.fetchrow(query, briefing_date)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, briefing_date)
        return self._row_to_briefing(row) if row is not None else None

    async def get_by_idempotency_key(
        self,
        idempotency_key: str,
        conn: Any | None = None,
    ) -> DailyBriefing | None:
        """Fetch a briefing record by idempotency key."""
        query = f"SELECT {self._SELECT_COLS} FROM daily_briefings WHERE idempotency_key = $1"
        if conn is not None:
            row = await conn.fetchrow(query, idempotency_key)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, idempotency_key)
        return self._row_to_briefing(row) if row is not None else None

    async def save_generated_briefing(
        self,
        briefing: DailyBriefing,
        *,
        overwrite_sent: bool = False,
        conn: Any | None = None,
    ) -> DailyBriefing:
        """Persist a GENERATED briefing before sending, protecting SENT/SENDING rows."""
        where_clause = (
            ""
            if overwrite_sent
            else "WHERE daily_briefings.status NOT IN ('SENT', 'SENDING')"
        )
        query = f"""
            INSERT INTO daily_briefings (
                user_id, briefing_date, idempotency_key, content_html, content_text,
                selected_item_ids, status, execution_id
            )
            VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7, $8)
            ON CONFLICT (briefing_date) DO UPDATE SET
                user_id = COALESCE(EXCLUDED.user_id, daily_briefings.user_id),
                idempotency_key = EXCLUDED.idempotency_key,
                content_html = EXCLUDED.content_html,
                content_text = EXCLUDED.content_text,
                selected_item_ids = EXCLUDED.selected_item_ids,
                status = EXCLUDED.status,
                error_message = NULL,
                execution_id = EXCLUDED.execution_id,
                updated_at = NOW()
            {where_clause}
            RETURNING {self._SELECT_COLS}
        """
        args = (
            briefing.user_id,
            briefing.briefing_date,
            briefing.idempotency_key,
            briefing.content_html,
            briefing.content_text,
            json.dumps([str(item_id) for item_id in briefing.selected_item_ids]),
            DeliveryStatus.GENERATED.value,
            briefing.execution_id,
        )
        if conn is not None:
            row = await conn.fetchrow(query, *args)
            if row is not None:
                return self._row_to_briefing(row)
            existing = await self.get_by_date(briefing.briefing_date, conn=conn)
            assert existing is not None
            return existing

        async with self._db.connection() as pooled_conn:
            row = await pooled_conn.fetchrow(query, *args)
            if row is not None:
                return self._row_to_briefing(row)
            existing = await self.get_by_date(briefing.briefing_date, conn=pooled_conn)
            assert existing is not None
            return existing

    async def claim_for_sending(
        self,
        briefing_id: UUID,
        *,
        force: bool = False,
        conn: Any | None = None,
    ) -> DailyBriefing | None:
        """Atomically transition GENERATED/FAILED -> SENDING, returning None if already claimed."""
        query = f"""
            UPDATE daily_briefings
            SET status = $2,
                error_message = NULL,
                updated_at = NOW()
            WHERE id = $1
              AND ($3::boolean OR status IN ('GENERATED', 'FAILED'))
            RETURNING {self._SELECT_COLS}
        """
        args = (briefing_id, DeliveryStatus.SENDING.value, force)
        if conn is not None:
            row = await conn.fetchrow(query, *args)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, *args)
        return self._row_to_briefing(row) if row is not None else None

    async def mark_sent(
        self,
        briefing_id: UUID,
        *,
        provider_message_id: str,
        sent_at: datetime,
        conn: Any | None = None,
    ) -> DailyBriefing:
        """Mark a briefing as SENT and store the provider message ID."""
        query = f"""
            UPDATE daily_briefings
            SET status = $2,
                provider_message_id = $3,
                sent_at = $4,
                error_message = NULL,
                updated_at = NOW()
            WHERE id = $1
            RETURNING {self._SELECT_COLS}
        """
        args = (briefing_id, DeliveryStatus.SENT.value, provider_message_id, sent_at)
        if conn is not None:
            row = await conn.fetchrow(query, *args)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, *args)
        return self._row_to_briefing(row)

    async def mark_failed(
        self,
        briefing_id: UUID,
        *,
        error_message: str,
        conn: Any | None = None,
    ) -> DailyBriefing:
        """Mark a briefing delivery attempt as FAILED."""
        query = f"""
            UPDATE daily_briefings
            SET status = $2,
                error_message = $3,
                updated_at = NOW()
            WHERE id = $1
            RETURNING {self._SELECT_COLS}
        """
        args = (briefing_id, DeliveryStatus.FAILED.value, error_message[:1000])
        if conn is not None:
            row = await conn.fetchrow(query, *args)
        else:
            async with self._db.connection() as pooled_conn:
                row = await pooled_conn.fetchrow(query, *args)
        return self._row_to_briefing(row)

    async def get_next_attempt_number(
        self,
        briefing_id: UUID,
        conn: Any | None = None,
    ) -> int:
        """Return the next sequential attempt number for delivery_attempts."""
        query = (
            "SELECT COALESCE(MAX(attempt_number), 0) + 1 "
            "FROM delivery_attempts WHERE briefing_id = $1"
        )
        if conn is not None:
            next_num = await conn.fetchval(query, briefing_id)
        else:
            async with self._db.connection() as pooled_conn:
                next_num = await pooled_conn.fetchval(query, briefing_id)
        return int(next_num or 1)

    async def record_delivery_attempt(
        self,
        briefing_id: UUID,
        *,
        attempt_number: int,
        status: DeliveryStatus,
        provider_message_id: str | None = None,
        error_message: str | None = None,
        attempted_at: datetime | None = None,
        conn: Any | None = None,
    ) -> None:
        """Insert an immutable audit record into delivery_attempts."""
        query = """
            INSERT INTO delivery_attempts (
                briefing_id, attempt_number, status, provider_message_id,
                error_message, attempted_at
            )
            VALUES ($1, $2, $3, $4, $5, COALESCE($6, NOW()))
        """
        args = (
            briefing_id,
            attempt_number,
            status.value,
            provider_message_id,
            error_message[:1000] if error_message else None,
            attempted_at,
        )
        if conn is not None:
            await conn.execute(query, *args)
        else:
            async with self._db.connection() as pooled_conn:
                await pooled_conn.execute(query, *args)
