"""Tests for Pydantic domain models and timestamp/validation rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.models import (
    Category,
    CollectedItem,
    DailyBriefing,
    DeliveryStatus,
    ItemSnapshot,
    MaturityLevel,
    PersonalizationResult,
    ProjectProfile,
    RecommendationAction,
    ResearchAnalysis,
    TechnologyItem,
    TechnologyStatus,
    UserProfile,
)


def test_collected_item_preserves_none_and_normalizes_utc() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    published_ist = datetime(2026, 12, 8, 20, 0, tzinfo=ist)

    item = CollectedItem(
        external_id="org/repo",
        title="Example Agent SDK",
        category=Category.AGENT_FRAMEWORK,
        source_name="github",
        source_url="https://github.com/org/repo",
        published_at=published_ist,
        discovered_at=datetime(2026, 12, 8, 15, 0),
    )

    assert item.github_stars is None
    assert item.downloads is None
    assert item.published_at == datetime(2026, 12, 8, 14, 30, tzinfo=UTC)
    assert item.discovered_at.tzinfo == UTC


def test_technology_item_rejects_invalid_url_and_negative_snapshot_metrics() -> None:
    with pytest.raises(ValueError):
        TechnologyItem(
            canonical_key="url:bad",
            canonical_url="not-a-url",
            title="Bad URL",
            category=Category.OPEN_SOURCE,
        )

    with pytest.raises(ValueError):
        ItemSnapshot(
            technology_item_id=uuid4(),
            stars=-1,
        )


def test_technology_item_defaults() -> None:
    item = TechnologyItem(
        canonical_key="github:acme/agentstorm",
        canonical_url="https://github.com/acme/agentstorm",
        title="AgentStorm",
        category=Category.DEVELOPER_TOOL,
    )
    assert item.status == TechnologyStatus.DISCOVERED
    assert item.first_seen_at.tzinfo == UTC
    assert item.tags == []
    assert item.metadata == {}


def test_user_profile_validation() -> None:
    profile = UserProfile(
        interests=["agentic_ai", "mcp"],
        preferred_categories=[Category.AGENT_FRAMEWORK, Category.MODEL],
        projects=[ProjectProfile(name="Watchout AI", technologies=["multi_agent_systems"])],
        timezone="Asia/Kolkata",
        email="dev@example.com",
    )
    assert profile.email == "dev@example.com"

    with pytest.raises(ValueError, match="Invalid email"):
        UserProfile(email="not-an-email")

    with pytest.raises(ValueError, match="Invalid IANA timezone"):
        UserProfile(email="dev@example.com", timezone="Invalid/Zone")


def test_research_and_personalization_models() -> None:
    analysis = ResearchAnalysis(
        summary="A concise runtime for tool-calling agents.",
        problem_solved="Simplifies structured tool execution.",
        key_features=["Typed schemas", "Async execution"],
        differentiation="Zero external orchestration daemon required.",
        practical_use_cases=["Daily intelligence pipelines"],
        maturity=MaturityLevel.EARLY,
        limitations=["Young ecosystem"],
        verified_facts=["Supports Python 3.12+"],
        unverified_claims=["Claims 10x faster execution without public benchmark"],
        supporting_sources=["https://github.com/acme/tool-runtime"],
    )
    assert analysis.maturity == MaturityLevel.EARLY

    personalization = PersonalizationResult(
        technology="Tool Runtime",
        interest_relevance=90,
        project_relevance=85,
        learning_value=80,
        related_projects=["Watchout AI"],
        recommendation=RecommendationAction.EXPERIMENT,
        reason="Fits tool-calling orchestration needs.",
    )
    assert personalization.recommendation == RecommendationAction.EXPERIMENT

    with pytest.raises(ValueError):
        PersonalizationResult(
            technology="Bad Score",
            interest_relevance=120,
            project_relevance=50,
            learning_value=50,
            recommendation=RecommendationAction.IGNORE,
            reason="Out of range",
        )


def test_daily_briefing_model() -> None:
    briefing = DailyBriefing(
        briefing_date=datetime(2026, 12, 8, tzinfo=UTC).date(),
        idempotency_key="agentstorm:user-1:2026-12-08",
        status=DeliveryStatus.GENERATED,
    )
    assert briefing.status == DeliveryStatus.GENERATED
    assert briefing.selected_item_ids == []
