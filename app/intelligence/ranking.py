"""Deterministic scoring and candidate ranking engine."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.config.loader import ScoringConfig
from app.models.profile import UserProfile
from app.models.technology import SourceObservation, TechnologyItem, ensure_utc, utc_now
from app.processing.categorization import DevelopmentType, classify_development_type
from app.processing.snapshots import MetricGrowth


class PriorityTier(StrEnum):
    """Configurable priority bucket derived from final weighted score."""

    HIGH_PRIORITY = "high_priority"
    WORTH_INCLUDING = "worth_including"
    RESEARCH_SELECTIVELY = "research_selectively"
    IGNORE = "ignore"


class ScoreBreakdown(BaseModel):
    """Normalized 0-100 component scores contributing to the final ranking score."""

    personal_relevance: float = Field(ge=0.0, le=100.0)
    technical_usefulness: float = Field(ge=0.0, le=100.0)
    community_traction: float = Field(ge=0.0, le=100.0)
    source_credibility: float = Field(ge=0.0, le=100.0)
    novelty_recency: float = Field(ge=0.0, le=100.0)
    available_signals: list[str] = Field(default_factory=list)


class RankedCandidate(BaseModel):
    """Ranked technology candidate ready for selective LLM research."""

    item: TechnologyItem
    observations: list[SourceObservation] = Field(default_factory=list)
    growth: MetricGrowth | None = None
    development_type: DevelopmentType
    final_score: float = Field(ge=0.0, le=100.0)
    tier: PriorityTier
    breakdown: ScoreBreakdown
    matched_interests: list[str] = Field(default_factory=list)
    matched_projects: list[str] = Field(default_factory=list)
    excluded_reason: str | None = None


@dataclass(frozen=True)
class RankingInput:
    """Bundled item, provenance observations, and optional snapshot history."""

    item: TechnologyItem
    observations: list[SourceObservation] = field(default_factory=list)
    growth: MetricGrowth | None = None


_SOURCE_CREDIBILITY_BASE: dict[str, float] = {
    "rss": 88.0,
    "huggingface": 76.0,
    "arxiv": 74.0,
    "github": 74.0,
    "hackernews": 66.0,
}

_SYNONYM_HINTS: dict[str, tuple[str, ...]] = {
    "agentic_ai": ("agentic", "ai agent", "ai agents", "autonomous agent", "tool calling"),
    "multi_agent_systems": ("multi-agent", "multi agent", "multi_agent", "swarm", "a2a"),
    "llm_infrastructure": ("inference", "serving", "quantization", "vllm", "sglang", "runtime"),
    "mcp": ("mcp", "model context protocol"),
    "a2a": ("a2a", "agent2agent", "agent-to-agent"),
    "rag": ("rag", "retrieval-augmented", "retrieval augmented", "rerank"),
    "vector_databases": ("vector database", "vector db", "vector search", "embedding", "ann"),
    "open_source_ai": ("open source", "open-source", "open-weight", "open weight"),
    "model_evaluation": ("evaluation", "benchmark", "leaderboard"),
    "multimodal_ai": ("multimodal", "vision-language", "vlm"),
    "agentic_workflows": (
        "agentic workflow",
        "agentic workflows",
        "agent workflow",
        "orchestration",
    ),
    "content_generation": (
        "content generation",
        "text-generation",
        "text generation",
        "copywriting",
    ),
    "tool_calling": ("tool calling", "function calling", "mcp"),
}

_SUBSTANCE_KEYWORDS = (
    "benchmark",
    "open-source",
    "open source",
    "open-weight",
    "sdk",
    "cli",
    "weights",
    "inference",
    "evaluation",
    "protocol",
    "architecture",
    "api",
    "mcp",
    "rag",
    "quantization",
    "runtime",
)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return round(max(low, min(high, value)), 2)


def _term_matches(term: str, haystack: str) -> bool:
    cleaned = term.strip().lower().replace("_", " ")
    if not cleaned:
        return False
    if len(cleaned) <= 4 and " " not in cleaned:
        return bool(re.search(rf"\b{re.escape(cleaned)}\b", haystack))
    return cleaned in haystack


def _expand_interest_terms(raw_term: str) -> list[str]:
    key = raw_term.strip().lower()
    terms = [key.replace("_", " ")]
    if key in _SYNONYM_HINTS:
        terms.extend(_SYNONYM_HINTS[key])
    else:
        for part in key.split("_"):
            if len(part) >= 3 and part not in {"systems", "tools"}:
                terms.append(part)
    return list(dict.fromkeys(terms))


def _score_personal_relevance(
    item: TechnologyItem,
    profile: UserProfile,
) -> tuple[float, list[str], list[str], str | None]:
    searchable = " ".join(
        [
            item.title,
            item.description or "",
            " ".join(item.tags),
            item.category.value,
        ]
    ).lower()

    for excluded in profile.excluded_topics:
        if any(_term_matches(term, searchable) for term in _expand_interest_terms(excluded)):
            return 0.0, [], [], f"Excluded topic matched: {excluded}"

    matched_interests: list[str] = []
    for interest in profile.interests:
        terms = _expand_interest_terms(interest)
        if any(_term_matches(term, searchable) for term in terms):
            matched_interests.append(interest)

    matched_projects: list[str] = []
    project_hits = 0
    for project in profile.projects:
        hit_count = 0
        for tech in project.technologies:
            terms = _expand_interest_terms(tech)
            if any(_term_matches(term, searchable) for term in terms):
                hit_count += 1
        if hit_count > 0:
            matched_projects.append(project.name)
            project_hits += min(hit_count, 3)

    # Diminishing returns curve so matching 1-3 core interests yields strong relevance
    if len(matched_interests) == 0:
        interest_score = 0.0
    elif len(matched_interests) == 1:
        interest_score = 28.0
    elif len(matched_interests) == 2:
        interest_score = 44.0
    else:
        interest_score = 55.0

    project_score = (
        min(30.0, len(matched_projects) * 12.0 + project_hits * 8.0)
        if matched_projects
        else 0.0
    )

    if profile.preferred_categories:
        category_score = 15.0 if item.category in profile.preferred_categories else 0.0
    else:
        category_score = 8.0

    total = _clamp(interest_score + project_score + category_score)
    return total, matched_interests, matched_projects, None


def _score_technical_usefulness(
    item: TechnologyItem,
    observations: Sequence[SourceObservation],
) -> tuple[float, list[str]]:
    signals: list[str] = []
    score = 35.0

    desc = (item.description or "").strip()
    if len(desc) >= 120:
        score += 18.0
        signals.append("detailed_description")
    elif len(desc) >= 35:
        score += 15.0
        signals.append("description")
    elif not desc:
        score -= 8.0

    if item.metadata.get("language"):
        score += 10.0
        signals.append("programming_language")
    if item.metadata.get("latest_release"):
        score += 12.0
        signals.append("github_release")
    if item.metadata.get("pipeline_tag") or item.metadata.get("library_name"):
        score += 15.0
        signals.append("hf_pipeline_metadata")
    if item.canonical_key.startswith("arxiv:"):
        score += 6.0
        signals.append("primary_paper")

    sources = {obs.source_name for obs in observations}
    if "rss" in sources:
        score += 14.0
        signals.append("official_announcement")
    if len(sources) >= 2:
        score += 10.0
        signals.append("multi_source")

    haystack = f"{item.title} {desc} {' '.join(item.tags)}".lower()
    keyword_hits = sum(1 for kw in _SUBSTANCE_KEYWORDS if _term_matches(kw, haystack))
    if keyword_hits:
        score += min(12.0, keyword_hits * 4.0)
        signals.append("technical_keywords")

    return _clamp(score), signals


def _log_scale(value: int | float, *, anchor_high: float) -> float:
    """Scale non-negative popularity counts smoothly onto 0-100 using log10."""
    if value <= 0:
        return 10.0
    ratio = math.log10(value + 1.0) / math.log10(anchor_high + 1.0)
    return _clamp(ratio * 95.0)


def _score_community_traction(
    item: TechnologyItem,
    observations: Sequence[SourceObservation],
    growth: MetricGrowth | None,
) -> tuple[float, list[str]]:
    subscores: list[float] = []
    signals: list[str] = []

    obs_by_source: dict[str, SourceObservation] = {
        obs.source_name: obs
        for obs in sorted(observations, key=lambda o: o.observed_at)
    }
    sources = set(obs_by_source.keys())

    # GitHub traction: blend star level with historical star growth (never stars alone)
    stars = growth.current_stars if growth and growth.current_stars is not None else None
    if stars is None and "github" in obs_by_source:
        raw_stars = obs_by_source["github"].source_metrics.get("stars")
        if isinstance(raw_stars, int) and raw_stars >= 0:
            stars = raw_stars

    if stars is not None:
        base_star_score = _log_scale(stars, anchor_high=25000.0)
        growth_bonus = 0.0
        if growth and growth.stars_delta is not None and growth.stars_delta > 0:
            growth_bonus += min(18.0, math.log10(growth.stars_delta + 1.0) * 8.0)
            if growth.stars_growth_pct is not None and growth.stars_growth_pct >= 10.0:
                growth_bonus += min(10.0, growth.stars_growth_pct / 5.0)
            signals.append(f"github_star_growth:+{growth.stars_delta}")
        elif item.is_new_release:
            # Freshly created repo gaining initial stars deserves a small velocity boost
            growth_bonus += 8.0
        subscores.append(_clamp(base_star_score * 0.78 + growth_bonus))
        signals.append("github_stars")

    # Hugging Face traction: downloads, likes, trending score, and growth deltas
    downloads = (
        growth.current_downloads if growth and growth.current_downloads is not None else None
    )
    likes = growth.current_likes if growth and growth.current_likes is not None else None
    trending = None
    if "huggingface" in obs_by_source:
        hf_metrics = obs_by_source["huggingface"].source_metrics
        if downloads is None and isinstance(hf_metrics.get("downloads"), int):
            downloads = hf_metrics["downloads"]
        if likes is None and isinstance(hf_metrics.get("likes"), int):
            likes = hf_metrics["likes"]
        if isinstance(hf_metrics.get("trending_score"), (int, float)):
            trending = float(hf_metrics["trending_score"])

    if downloads is not None or likes is not None or trending is not None:
        hf_parts: list[float] = []
        if downloads is not None:
            hf_parts.append(_log_scale(downloads, anchor_high=200000.0))
            signals.append("hf_downloads")
        if likes is not None:
            hf_parts.append(_log_scale(likes, anchor_high=1500.0))
            signals.append("hf_likes")
        if trending is not None and trending > 0:
            hf_parts.append(_clamp(40.0 + min(55.0, trending * 1.2)))
            signals.append("hf_trending")
        hf_score = sum(hf_parts) / len(hf_parts)
        if growth and growth.downloads_delta is not None and growth.downloads_delta > 0:
            hf_score += min(15.0, math.log10(growth.downloads_delta + 1.0) * 5.0)
            signals.append(f"hf_download_growth:+{growth.downloads_delta}")
        subscores.append(_clamp(hf_score))

    # Hacker News traction: points and comments
    if "hackernews" in obs_by_source:
        hn_metrics = obs_by_source["hackernews"].source_metrics
        hn_score_raw = hn_metrics.get("score")
        descendants = hn_metrics.get("descendants")
        if isinstance(hn_score_raw, int) and hn_score_raw >= 0:
            hn_sub = _log_scale(hn_score_raw, anchor_high=600.0)
            if isinstance(descendants, int) and descendants > 0:
                hn_sub = hn_sub * 0.75 + _log_scale(descendants, anchor_high=250.0) * 0.25
            subscores.append(_clamp(hn_sub))
            signals.append("hackernews_engagement")

    # Cross-source coverage boosts confidence in traction
    if len(sources) >= 2:
        subscores.append(_clamp(68.0 + (len(sources) - 2) * 12.0))
        signals.append(f"multi_source_count:{len(sources)}")

    if subscores:
        # Blend strongest traction signal with average so multi-source items don't get diluted
        blended = max(subscores) * 0.70 + (sum(subscores) / len(subscores)) * 0.30
        return _clamp(blended), signals

    # Missing metrics must NOT become zero: apply fair source-calibrated neutral baseline
    if "rss" in sources:
        signals.append("traction:neutral_official_rss")
        return 55.0, signals
    if "arxiv" in sources or item.canonical_key.startswith("arxiv:"):
        signals.append("traction:neutral_arxiv")
        return 45.0, signals

    signals.append("traction:neutral_missing_metrics")
    return 48.0, signals


def _score_source_credibility(
    item: TechnologyItem,
    observations: Sequence[SourceObservation],
) -> float:
    sources = {obs.source_name for obs in observations}
    if not sources:
        prefix = item.canonical_key.split(":", 1)[0].lower()
        sources = {prefix} if prefix in _SOURCE_CREDIBILITY_BASE else set()

    base = max(_SOURCE_CREDIBILITY_BASE.get(src, 60.0) for src in sources) if sources else 60.0

    extra_sources = max(0, len(sources) - 1)
    bonus = min(16.0, extra_sources * 8.0)
    if item.metadata.get("latest_release"):
        bonus += 5.0
    if item.author:
        bonus += 3.0

    return _clamp(base + bonus)


def _score_novelty_recency(
    item: TechnologyItem,
    development_type: DevelopmentType,
    *,
    now: datetime,
) -> float:
    reference_ts = ensure_utc(item.published_at) or ensure_utc(item.first_seen_at) or now
    age_days = max(0.0, (now - reference_ts).total_seconds() / 86400.0)

    if age_days <= 1.0:
        base = 86.0
    elif age_days <= 2.0:
        base = 78.0
    elif age_days <= 4.0:
        base = 68.0
    elif age_days <= 7.0:
        base = 56.0
    elif age_days <= 14.0:
        base = 44.0
    else:
        base = 30.0

    type_bonus = {
        DevelopmentType.NEW_RELEASE: 14.0,
        DevelopmentType.MAJOR_UPDATE: 12.0,
        DevelopmentType.GAINING_TRACTION: 10.0,
        DevelopmentType.RESEARCH_DEVELOPMENT: 8.0,
        DevelopmentType.ECOSYSTEM_IMPROVEMENT: 4.0,
    }[development_type]

    return _clamp(base + type_bonus)


def _assign_tier(score: float, scoring: ScoringConfig) -> PriorityTier:
    if score >= scoring.thresholds.high_priority:
        return PriorityTier.HIGH_PRIORITY
    if score >= scoring.thresholds.worth_including:
        return PriorityTier.WORTH_INCLUDING
    if score >= scoring.thresholds.research_selectively:
        return PriorityTier.RESEARCH_SELECTIVELY
    return PriorityTier.IGNORE


def score_candidate(
    candidate: RankingInput,
    profile: UserProfile,
    scoring: ScoringConfig,
    *,
    now: datetime | None = None,
) -> RankedCandidate:
    """Compute a deterministic weighted score and priority tier for one candidate."""
    reference_now = ensure_utc(now) or utc_now()
    item = candidate.item
    observations = list(candidate.observations)
    growth = candidate.growth

    dev_type = classify_development_type(
        item,
        stars_delta=growth.stars_delta if growth else None,
        downloads_delta=growth.downloads_delta if growth else None,
        now=reference_now,
    )

    relevance, matched_interests, matched_projects, excluded_reason = _score_personal_relevance(
        item,
        profile,
    )
    usefulness, usefulness_signals = _score_technical_usefulness(item, observations)
    traction, traction_signals = _score_community_traction(item, observations, growth)
    credibility = _score_source_credibility(item, observations)
    novelty = _score_novelty_recency(item, dev_type, now=reference_now)

    w = scoring.weights
    if excluded_reason is not None:
        final_score = 0.0
    else:
        final_score = _clamp(
            w.personal_relevance * relevance
            + w.technical_usefulness * usefulness
            + w.community_traction * traction
            + w.source_credibility * credibility
            + w.novelty_recency * novelty
        )

    breakdown = ScoreBreakdown(
        personal_relevance=relevance,
        technical_usefulness=usefulness,
        community_traction=traction,
        source_credibility=credibility,
        novelty_recency=novelty,
        available_signals=[*usefulness_signals, *traction_signals],
    )

    return RankedCandidate(
        item=item,
        observations=observations,
        growth=growth,
        development_type=dev_type,
        final_score=final_score,
        tier=_assign_tier(final_score, scoring),
        breakdown=breakdown,
        matched_interests=matched_interests,
        matched_projects=matched_projects,
        excluded_reason=excluded_reason,
    )


def rank_candidates(
    candidates: Sequence[RankingInput],
    profile: UserProfile,
    scoring: ScoringConfig,
    *,
    now: datetime | None = None,
) -> list[RankedCandidate]:
    """Score and sort candidates deterministically from highest to lowest priority."""
    reference_now = ensure_utc(now) or utc_now()
    scored = [
        score_candidate(candidate, profile, scoring, now=reference_now)
        for candidate in candidates
    ]
    return sorted(
        scored,
        key=lambda c: (-c.final_score, -c.breakdown.personal_relevance, c.item.canonical_key),
    )
