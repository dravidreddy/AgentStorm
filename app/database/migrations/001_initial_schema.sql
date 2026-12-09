-- AgentStorm Milestone 1 Initial Schema
-- Target: PostgreSQL 15+ (Supabase PostgreSQL)

CREATE TABLE IF NOT EXISTS technology_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_key TEXT NOT NULL UNIQUE,
    canonical_url TEXT UNIQUE,
    title TEXT NOT NULL,
    description TEXT,
    category TEXT NOT NULL,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'discovered',
    author TEXT,
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_new_release BOOLEAN NOT NULL DEFAULT FALSE,
    is_major_update BOOLEAN NOT NULL DEFAULT FALSE,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_technology_items_category
    ON technology_items (category);

CREATE INDEX IF NOT EXISTS idx_technology_items_status
    ON technology_items (status);

CREATE INDEX IF NOT EXISTS idx_technology_items_first_seen_at
    ON technology_items (first_seen_at DESC);

CREATE TABLE IF NOT EXISTS source_observations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    technology_item_id UUID NOT NULL
        REFERENCES technology_items (id) ON DELETE CASCADE,
    source_name TEXT NOT NULL,
    source_url TEXT NOT NULL,
    external_id TEXT,
    observed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    source_metrics JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_source_observations_item_id
    ON source_observations (technology_item_id);

CREATE INDEX IF NOT EXISTS idx_source_observations_source_observed
    ON source_observations (source_name, observed_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS idx_source_observations_source_external_id
    ON source_observations (source_name, external_id)
    WHERE external_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS item_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    technology_item_id UUID NOT NULL
        REFERENCES technology_items (id) ON DELETE CASCADE,
    captured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    stars INTEGER,
    forks INTEGER,
    downloads BIGINT,
    likes INTEGER
);

CREATE INDEX IF NOT EXISTS idx_item_snapshots_item_captured
    ON item_snapshots (technology_item_id, captured_at DESC);

CREATE TABLE IF NOT EXISTS user_profile (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    interests JSONB NOT NULL DEFAULT '[]'::jsonb,
    preferred_categories JSONB NOT NULL DEFAULT '[]'::jsonb,
    projects JSONB NOT NULL DEFAULT '[]'::jsonb,
    preferred_depth TEXT NOT NULL DEFAULT 'technical',
    excluded_topics JSONB NOT NULL DEFAULT '[]'::jsonb,
    timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    email TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS daily_briefings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID
        REFERENCES user_profile (id) ON DELETE SET NULL,
    briefing_date DATE NOT NULL UNIQUE,
    idempotency_key TEXT NOT NULL UNIQUE,
    content_html TEXT,
    content_text TEXT,
    selected_item_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'PENDING',
    provider_message_id TEXT,
    error_message TEXT,
    sent_at TIMESTAMPTZ,
    execution_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_daily_briefings_status
    ON daily_briefings (status);

CREATE TABLE IF NOT EXISTS delivery_attempts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    briefing_id UUID NOT NULL
        REFERENCES daily_briefings (id) ON DELETE CASCADE,
    attempt_number INTEGER NOT NULL,
    status TEXT NOT NULL,
    provider_message_id TEXT,
    error_message TEXT,
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_delivery_attempts_briefing_id
    ON delivery_attempts (briefing_id, attempt_number);

CREATE TABLE IF NOT EXISTS execution_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    execution_id TEXT NOT NULL UNIQUE,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'running',
    items_collected INTEGER NOT NULL DEFAULT 0,
    items_selected INTEGER NOT NULL DEFAULT 0,
    total_cost_usd NUMERIC(10, 6) NOT NULL DEFAULT 0,
    error_summary TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_execution_records_started_at
    ON execution_records (started_at DESC);

CREATE TABLE IF NOT EXISTS llm_usage (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    execution_id TEXT
        REFERENCES execution_records (execution_id) ON DELETE SET NULL,
    stage TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_name TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd NUMERIC(10, 6) NOT NULL DEFAULT 0,
    duration_ms INTEGER,
    status TEXT NOT NULL,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_llm_usage_execution_id
    ON llm_usage (execution_id);
