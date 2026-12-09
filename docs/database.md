# AgentStorm Database Documentation (Milestone 1)

## Connection Strategy

AgentStorm connects directly to **Supabase PostgreSQL** via `DATABASE_URL` using `asyncpg` (`app/database/client.py`).

Why direct PostgreSQL via `DATABASE_URL` rather than the Supabase REST client:
- Native SQL migrations (`app/database/migrations/*.sql`) with transactional checksum tracking.
- Atomic multi-table transactions (`async with db.transaction() as conn:`) for canonical items, source observations, snapshots, and briefing state transitions.
- Standard parameterized PostgreSQL queries (`$1, $2, ...`) with zero vendor lock-in.

### Pooler & TLS Notes
- If using Supabase's PgBouncer Transaction/Session Pooler (port `6543` or host containing `pooler`), `Settings.effective_statement_cache_size()` automatically sets `statement_cache_size=0` so `asyncpg` does not conflict with pooled prepared statements.
- Include `?sslmode=require` on your Supabase `DATABASE_URL`.

## Migrations

SQL migrations live in `app/database/migrations/` and are executed in lexicographical order by `app/database/migrator.py`.

Applied migrations are recorded in `schema_migrations` alongside their SHA-256 checksum. Never edit an already-applied migration file—add a new numbered `.sql` file instead.

Run migrations on startup:
```bash
python -m app.main --migrate
```

Seed or update the personal `user_profile` row:
```bash
python -m scripts.seed_profile
```

## Milestone 1 Tables (`001_initial_schema.sql`)

- `technology_items`: Canonical technology records keyed by `canonical_key` (and unique nullable `canonical_url`), preserving earliest `first_seen_at`.
- `source_observations`: Per-source evidence linked to `technology_items`, preserving provenance across GitHub, Hugging Face, Hacker News, arXiv, and RSS.
- `item_snapshots`: Historical traction metrics (`stars`, `forks`, `downloads`, `likes`) for velocity calculations.
- `user_profile`: Personal interests, active projects, excluded topics, timezone, and delivery email.
- `daily_briefings`: Generated daily reports, delivery state machine (`PENDING -> GENERATED -> SENDING -> SENT / FAILED`), and DB-enforced idempotency.
- `delivery_attempts`: Retry/audit history for email sends.
- `execution_records`: Pipeline run audit records.
- `llm_usage`: Token and cost accounting per stage and execution.
