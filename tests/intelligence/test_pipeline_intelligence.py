"""Unit tests for Milestone 4 enrichment, research, personalization, briefing, and quality."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx

from app.intelligence import (
    PriorityTier,
    RankedCandidate,
    ScoreBreakdown,
    build_fallback_briefing,
    enrich_candidates,
    generate_briefing,
    personalize_candidates,
    render_briefing_markdown,
    research_candidates,
    review_and_validate_briefing,
    select_top_items,
    validate_briefing_deterministic,
)
from app.models import (
    BriefingItemEntry,
    BriefingSection,
    Category,
    DailyBriefingContent,
    MaturityLevel,
    PersonalizationResult,
    ProjectProfile,
    QualityReviewResult,
    RecommendationAction,
    ResearchAnalysis,
    SourceObservation,
    TechnologyItem,
    UserProfile,
)
from app.processing import DevelopmentType
from app.providers import BaseLLMProvider, LLMCallResult, LLMProviderError
from app.utils.cost_tracking import CostTracker


class ScriptedLLMProvider(BaseLLMProvider):
    """Deterministic scripted LLM provider test double."""

    provider_name = "gemini"
    model_name = "gemini-2.5-flash"

    def __init__(self, outputs: list[Any]) -> None:
        self._outputs = list(outputs)
        self.calls: list[str] = []

    async def generate(
        self,
        prompt: str,
        response_schema: type[Any],
        *,
        system_instruction: str | None = None,
        temperature: float = 0.2,
    ) -> LLMCallResult[Any]:
        self.calls.append(prompt)
        next_val = self._outputs.pop(0)
        if isinstance(next_val, BaseException):
            raise next_val
        return LLMCallResult(
            parsed=next_val,
            raw_text="{}",
            provider=self.provider_name,
            model_name=self.model_name,
            input_tokens=500,
            output_tokens=150,
            duration_ms=100,
        )


def _make_ranked_candidate(
    key: str,
    title: str,
    url: str,
    *,
    score: float = 82.0,
    tier: PriorityTier = PriorityTier.HIGH_PRIORITY,
    category: Category = Category.AGENT_FRAMEWORK,
) -> RankedCandidate:
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    item_id = uuid4()
    return RankedCandidate(
        item=TechnologyItem(
            id=item_id,
            canonical_key=key,
            canonical_url=url,
            title=title,
            description=f"{title} technical description",
            category=category,
            first_seen_at=now,
            published_at=now,
            tags=["mcp", "agent"],
            is_new_release=True,
        ),
        observations=[
            SourceObservation(
                technology_item_id=item_id,
                source_name="github" if key.startswith("github:") else "huggingface",
                source_url=url,
                observed_at=now,
                source_metrics={"stars": 500},
            )
        ],
        development_type=DevelopmentType.NEW_RELEASE,
        final_score=score,
        tier=tier,
        breakdown=ScoreBreakdown(
            personal_relevance=85.0,
            technical_usefulness=80.0,
            community_traction=78.0,
            source_credibility=75.0,
            novelty_recency=95.0,
        ),
        matched_interests=["mcp", "agentic_ai"],
        matched_projects=["Watchout AI"],
    )


def _make_profile() -> UserProfile:
    return UserProfile(
        interests=["mcp", "agentic_ai"],
        preferred_categories=[Category.AGENT_FRAMEWORK, Category.MODEL],
        projects=[ProjectProfile(name="Watchout AI", technologies=["mcp", "multi_agent_systems"])],
        email="dev@example.com",
    )


def _make_research(url: str, *, include_fake_url: bool = False) -> ResearchAnalysis:
    sources = [url]
    if include_fake_url:
        sources.append("https://invented.invalid/hallucinated")
    return ResearchAnalysis(
        summary="Typed MCP gateway for agent orchestration.",
        problem_solved="Eliminates brittle hand-rolled tool adapters.",
        key_features=["Async stdio & HTTP transport"],
        differentiation="Zero external broker required.",
        practical_use_cases=["Connecting Watchout AI to external APIs"],
        maturity=MaturityLevel.EARLY,
        limitations=["Early API surface"],
        verified_facts=["Supports Python 3.12+"],
        unverified_claims=["Claims 5x throughput without public benchmark"],
        supporting_sources=sources,
    )


async def test_enrich_candidates_fetches_github_and_hf_and_ignores_404() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com" and request.url.path == "/repos/acme/mcp/readme":
            return httpx.Response(200, text="# Acme MCP\nDocs content")
        return httpx.Response(404)

    gh = _make_ranked_candidate("github:acme/mcp", "Acme MCP", "https://github.com/acme/mcp")
    hf = _make_ranked_candidate(
        "huggingface:model:org/missing-card",
        "Missing Card",
        "https://huggingface.co/org/missing-card",
        category=Category.MODEL,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        docs = await enrich_candidates([gh, hf], client)

    assert docs == {"github:acme/mcp": "# Acme MCP\nDocs content"}


async def test_research_and_personalization_pipeline_guards_urls_projects_and_budget() -> None:
    c1 = _make_ranked_candidate("github:acme/mcp", "Acme MCP", "https://github.com/acme/mcp")
    c2 = _make_ranked_candidate(
        "github:acme/ignored-cand",
        "Ignored Tech",
        "https://github.com/acme/ignored-cand",
        score=40.0,
        tier=PriorityTier.IGNORE,
    )

    provider = ScriptedLLMProvider(
        [
            _make_research("https://github.com/acme/mcp", include_fake_url=True),
            PersonalizationResult(
                technology="Acme MCP",
                interest_relevance=90,
                project_relevance=85,
                learning_value=80,
                related_projects=["Watchout AI", "Hallucinated Project"],
                recommendation=RecommendationAction.EXPERIMENT,
                reason="Directly improves MCP tool integration in Watchout AI.",
            ),
        ]
    )
    tracker = CostTracker(max_daily_cost_usd=0.10, execution_id="exec-test")

    researched = await research_candidates([c1, c2], provider, tracker, max_items=10)
    assert len(researched) == 1  # IGNORE tier skipped
    assert researched[0].analysis.supporting_sources == ["https://github.com/acme/mcp"]

    personalized = await personalize_candidates(researched, _make_profile(), provider, tracker)
    assert len(personalized) == 1
    assert personalized[0].personalization.related_projects == ["Watchout AI"]

    selected = select_top_items(personalized, max_items=10)
    assert len(selected) == 1


async def test_budget_exhaustion_triggers_factual_fallback() -> None:
    c1 = _make_ranked_candidate("github:acme/mcp", "Acme MCP", "https://github.com/acme/mcp")
    provider = ScriptedLLMProvider([])
    tracker = CostTracker(max_daily_cost_usd=0.0, execution_id="exec-zero")

    researched = await research_candidates([c1], provider, tracker)
    assert researched == []
    assert len(tracker.records) == 1
    assert tracker.records[0].status == "failed"

    briefing = await generate_briefing([], _make_profile(), provider, tracker)
    assert briefing.fallback_used is True
    assert briefing.sections == []

    ranked_fallback = await generate_briefing(
        [],
        _make_profile(),
        provider,
        tracker,
        fallback_candidates=[c1],
    )
    validated_fallback = await review_and_validate_briefing(
        ranked_fallback,
        [c1],
        provider,
        tracker,
    )
    assert validated_fallback.content.fallback_used is True
    assert len(validated_fallback.content.sections) == 1
    assert validated_fallback.content.sections[0].items[0].source_url == "https://github.com/acme/mcp"

    fallback = build_fallback_briefing([c1], briefing_date=datetime(2026, 12, 9, tzinfo=UTC).date())
    assert fallback.fallback_used is True
    assert len(fallback.sections) == 1
    md = render_briefing_markdown(fallback)
    assert "https://github.com/acme/mcp" in md


async def test_quality_gate_removes_duplicates_and_fixes_unverified_urls() -> None:
    c1 = _make_ranked_candidate("github:acme/mcp", "Acme MCP", "https://github.com/acme/mcp")
    provider = ScriptedLLMProvider(
        [
            _make_research("https://github.com/acme/mcp"),
            PersonalizationResult(
                technology="Acme MCP",
                interest_relevance=90,
                project_relevance=85,
                learning_value=80,
                related_projects=["Watchout AI"],
                recommendation=RecommendationAction.EXPERIMENT,
                reason="Clean fit for Watchout AI.",
            ),
        ]
    )
    tracker = CostTracker(max_daily_cost_usd=0.10)
    researched = await research_candidates([c1], provider, tracker)
    personalized = await personalize_candidates(researched, _make_profile(), provider, tracker)
    selected = select_top_items(personalized, max_items=10)

    bad_entry_1 = BriefingItemEntry(
        canonical_key="github:acme/mcp",
        title="Acme MCP",
        what_happened="New MCP server released.",
        why_it_matters="Helps tool calling.",
        should_explore="Experiment in Watchout AI.",
        recommendation=RecommendationAction.EXPERIMENT,
        related_projects=["Watchout AI", "Fake Project"],
        source_url="https://hallucinated.invalid/wrong-link",
        development_type="new_release",
    )
    bad_dup = bad_entry_1.model_copy()
    hallucinated_entry = bad_entry_1.model_copy(
        update={
            "canonical_key": "github:fake/invented",
            "title": "Invented Item",
            "source_url": "https://fake.invalid/item",
        }
    )

    draft = DailyBriefingContent(
        subject="Daily AI Briefing",
        executive_summary="Today's key update.",
        sections=[
            BriefingSection(
                title="Frameworks and Developer Tools",
                items=[bad_entry_1, bad_dup, hallucinated_entry],
            )
        ],
    )

    cleaned, issues = validate_briefing_deterministic(draft, selected, max_items=10)
    assert len(cleaned.sections) == 1
    assert len(cleaned.sections[0].items) == 1
    assert cleaned.sections[0].items[0].source_url == "https://github.com/acme/mcp"
    assert cleaned.sections[0].items[0].related_projects == ["Watchout AI"]
    assert len(issues) >= 3

    # Test LLM reviewer failure falls back cleanly to deterministic validation
    failing_reviewer = ScriptedLLMProvider([LLMProviderError("429 quota")])
    validated = await review_and_validate_briefing(draft, selected, failing_reviewer, tracker)
    assert validated.approved is True
    assert validated.content.sections[0].items[0].source_url == "https://github.com/acme/mcp"

    # Test LLM reviewer returning a revised briefing also gets deterministic post-validation
    good_reviewer = ScriptedLLMProvider(
        [
            QualityReviewResult(
                approved=True,
                issues=[],
                unsupported_claims=[],
                revised_briefing=cleaned,
            )
        ]
    )
    validated_ok = await review_and_validate_briefing(draft, selected, good_reviewer, tracker)
    assert validated_ok.approved is True
    assert validated_ok.llm_review is not None

    # Empty revised_briefing from reviewer must not discard valid pre_cleaned items
    empty_revision_reviewer = ScriptedLLMProvider(
        [
            QualityReviewResult(
                approved=False,
                issues=["Minor wording note"],
                unsupported_claims=[],
                revised_briefing=DailyBriefingContent(
                    subject="Empty",
                    executive_summary="Empty",
                    sections=[],
                ),
            )
        ]
    )
    preserved = await review_and_validate_briefing(
        draft,
        selected,
        empty_revision_reviewer,
        tracker,
    )
    assert len(preserved.content.sections) == 1
    assert preserved.content.fallback_used is False
