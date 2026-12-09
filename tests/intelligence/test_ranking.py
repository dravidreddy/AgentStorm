"""Unit tests for deterministic candidate ranking and scoring."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.config import ScoringConfig
from app.database import DatabaseClient
from app.intelligence import PriorityTier, RankingInput, rank_candidates, score_candidate
from app.main import run_ranking_stage
from app.models import (
    Category,
    ProjectProfile,
    SourceObservation,
    TechnologyItem,
    UserProfile,
)
from app.processing import MetricGrowth
from tests.test_database import FakeConnection, FakePool


def _make_profile() -> UserProfile:
    return UserProfile(
        id=uuid4(),
        interests=["agentic_ai", "mcp", "llm_infrastructure", "rag"],
        preferred_categories=[
            Category.AGENT_FRAMEWORK,
            Category.INFRASTRUCTURE,
            Category.MODEL,
            Category.RESEARCH,
        ],
        projects=[
            ProjectProfile(
                name="Watchout AI",
                technologies=["multi_agent_systems", "tool_calling", "mcp"],
            )
        ],
        excluded_topics=["crypto", "nft"],
        email="dev@example.com",
    )


def test_score_candidate_weighted_formula_and_high_priority_tier() -> None:
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    item_id = uuid4()
    item = TechnologyItem(
        id=item_id,
        canonical_key="github:acme/mcp-agent-runtime",
        canonical_url="https://github.com/acme/mcp-agent-runtime",
        title="MCP Multi-Agent Runtime",
        description=(
            "Open-source runtime for multi-agent tool calling and MCP server orchestration "
            "with inference benchmarks and SDK support."
        ),
        category=Category.AGENT_FRAMEWORK,
        first_seen_at=now - timedelta(hours=8),
        published_at=now - timedelta(hours=8),
        author="acme",
        tags=["mcp", "agentic", "tool-calling"],
        is_new_release=True,
        metadata={"language": "Python", "latest_release": {"tag_name": "v0.4.0"}},
    )
    obs = [
        SourceObservation(
            technology_item_id=item_id,
            source_name="github",
            source_url="https://github.com/acme/mcp-agent-runtime",
            observed_at=now,
            source_metrics={"stars": 1400},
        ),
        SourceObservation(
            technology_item_id=item_id,
            source_name="hackernews",
            source_url="https://news.ycombinator.com/item?id=99",
            observed_at=now,
            source_metrics={"score": 180, "descendants": 45},
        ),
    ]
    growth = MetricGrowth(
        technology_item_id=item_id,
        latest_captured_at=now,
        baseline_captured_at=now - timedelta(hours=24),
        current_stars=1400,
        stars_delta=350,
        stars_growth_pct=33.33,
    )

    scoring = ScoringConfig()
    ranked = score_candidate(
        RankingInput(item=item, observations=obs, growth=growth),
        _make_profile(),
        scoring,
        now=now,
    )

    b = ranked.breakdown
    expected = (
        0.25 * b.personal_relevance
        + 0.25 * b.technical_usefulness
        + 0.20 * b.community_traction
        + 0.15 * b.source_credibility
        + 0.15 * b.novelty_recency
    )
    assert ranked.final_score == pytest.approx(expected, abs=0.02)
    assert ranked.tier == PriorityTier.HIGH_PRIORITY
    assert ranked.final_score >= 80.0
    assert "Watchout AI" in ranked.matched_projects
    assert "mcp" in ranked.matched_interests


def test_missing_metrics_do_not_zero_out_arxiv_or_rss_traction() -> None:
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    item_id = uuid4()
    arxiv_item = TechnologyItem(
        id=item_id,
        canonical_key="arxiv:2612.01010",
        canonical_url="https://arxiv.org/abs/2612.01010",
        title="Efficient RAG Verification for Agentic Systems",
        description="We benchmark retrieval-augmented generation and tool calling accuracy.",
        category=Category.RESEARCH,
        first_seen_at=now - timedelta(hours=6),
        published_at=now - timedelta(hours=6),
        author="Research Lab",
        tags=["rag", "agentic"],
    )
    obs = [
        SourceObservation(
            technology_item_id=item_id,
            source_name="arxiv",
            source_url="https://arxiv.org/abs/2612.01010",
            observed_at=now,
            source_metrics={"author_count": 4},
        )
    ]

    ranked = score_candidate(
        RankingInput(item=arxiv_item, observations=obs, growth=None),
        _make_profile(),
        ScoringConfig(),
        now=now,
    )
    assert ranked.breakdown.community_traction >= 40.0
    assert "traction:neutral_arxiv" in ranked.breakdown.available_signals
    assert ranked.tier in {
        PriorityTier.RESEARCH_SELECTIVELY,
        PriorityTier.WORTH_INCLUDING,
        PriorityTier.HIGH_PRIORITY,
    }


def test_excluded_topics_and_historical_growth_beats_stagnation() -> None:
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    scoring = ScoringConfig()
    profile = _make_profile()

    excluded = RankingInput(
        item=TechnologyItem(
            id=uuid4(),
            canonical_key="github:acme/crypto-agent",
            title="Crypto NFT Trading Agent",
            description="Agentic crypto trading bot",
            category=Category.AGENT_FRAMEWORK,
            first_seen_at=now,
            published_at=now,
        )
    )

    growing_id = uuid4()
    growing = RankingInput(
        item=TechnologyItem(
            id=growing_id,
            canonical_key="github:acme/fast-mcp",
            title="Fast MCP Server",
            description="High throughput MCP server for tool calling",
            category=Category.AGENT_FRAMEWORK,
            first_seen_at=now - timedelta(hours=24),
            published_at=now - timedelta(days=5),
        ),
        observations=[
            SourceObservation(
                technology_item_id=growing_id,
                source_name="github",
                source_url="https://github.com/acme/fast-mcp",
                observed_at=now,
                source_metrics={"stars": 800},
            )
        ],
        growth=MetricGrowth(
            technology_item_id=growing_id,
            latest_captured_at=now,
            baseline_captured_at=now - timedelta(hours=24),
            current_stars=800,
            stars_delta=300,
            stars_growth_pct=60.0,
        ),
    )

    stagnant_id = uuid4()
    stagnant = RankingInput(
        item=TechnologyItem(
            id=stagnant_id,
            canonical_key="github:acme/flat-mcp",
            title="Flat MCP Server",
            description="High throughput MCP server for tool calling",
            category=Category.AGENT_FRAMEWORK,
            first_seen_at=now - timedelta(hours=24),
            published_at=now - timedelta(days=5),
        ),
        observations=[
            SourceObservation(
                technology_item_id=stagnant_id,
                source_name="github",
                source_url="https://github.com/acme/flat-mcp",
                observed_at=now,
                source_metrics={"stars": 800},
            )
        ],
        growth=MetricGrowth(
            technology_item_id=stagnant_id,
            latest_captured_at=now,
            baseline_captured_at=now - timedelta(hours=24),
            current_stars=800,
            stars_delta=0,
            stars_growth_pct=0.0,
        ),
    )

    run_1 = rank_candidates([excluded, stagnant, growing], profile, scoring, now=now)
    run_2 = rank_candidates([growing, excluded, stagnant], profile, scoring, now=now)

    assert [c.item.canonical_key for c in run_1] == [c.item.canonical_key for c in run_2]
    assert [c.final_score for c in run_1] == [c.final_score for c in run_2]
    assert run_1[0].item.canonical_key == "github:acme/fast-mcp"
    assert run_1[0].breakdown.community_traction > run_1[1].breakdown.community_traction
    assert run_1[-1].final_score == 0.0
    assert run_1[-1].tier == PriorityTier.IGNORE
    assert run_1[-1].excluded_reason is not None


async def test_run_ranking_stage_with_fake_db() -> None:
    from app.config import Settings, load_app_config

    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    item_id = uuid4()
    profile_id = uuid4()

    conn = FakeConnection()
    db = DatabaseClient("postgresql://postgres:secret@localhost:5432/agentstorm")
    db._pool = FakePool(conn)  # type: ignore[assignment]

    # Query order: get_primary_profile, list_recent, list_observations_for_items, get_snapshots
    conn.fetchrow_responses.append(
        {
            "id": profile_id,
            "interests": '["mcp"]',
            "preferred_categories": '["agent_framework"]',
            "projects": '[{"name": "Watchout AI", "description": null, "technologies": ["mcp"]}]',
            "preferred_depth": "technical",
            "excluded_topics": "[]",
            "timezone": "Asia/Kolkata",
            "email": "dev@example.com",
            "created_at": now,
            "updated_at": now,
        }
    )
    conn.fetch_responses.extend(
        [
            [
                {
                    "id": item_id,
                    "canonical_key": "github:acme/mcp-tool",
                    "canonical_url": "https://github.com/acme/mcp-tool",
                    "title": "Acme MCP Tool",
                    "description": (
                        "MCP server framework with async tool calling SDK and benchmarks"
                    ),
                    "category": "agent_framework",
                    "first_seen_at": now,
                    "published_at": now,
                    "status": "discovered",
                    "author": "acme",
                    "tags": '["mcp"]',
                    "is_new_release": True,
                    "is_major_update": False,
                    "metadata": '{"language": "Python"}',
                    "updated_at": now,
                }
            ],
            [
                {
                    "id": uuid4(),
                    "technology_item_id": item_id,
                    "source_name": "github",
                    "source_url": "https://github.com/acme/mcp-tool",
                    "external_id": "acme/mcp-tool",
                    "observed_at": now,
                    "source_metrics": '{"stars": 200}',
                }
            ],
            [
                {
                    "id": uuid4(),
                    "technology_item_id": item_id,
                    "captured_at": now,
                    "stars": 200,
                    "forks": 15,
                    "downloads": None,
                    "likes": None,
                },
                {
                    "id": uuid4(),
                    "technology_item_id": item_id,
                    "captured_at": now - timedelta(hours=24),
                    "stars": 120,
                    "forks": 10,
                    "downloads": None,
                    "likes": None,
                },
            ],
        ]
    )

    cfg = load_app_config(Settings(_env_file=None))
    _, ranked = await run_ranking_stage(db, cfg, top_n=5)
    assert len(ranked) == 1
    assert ranked[0].growth is not None
    assert ranked[0].growth.stars_delta == 80
    assert ranked[0].final_score > 65.0
