"""Selection, consolidated LLM briefing generation, and factual fallback builder."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.intelligence.personalization import PersonalizedCandidate
from app.intelligence.ranking import PriorityTier, RankedCandidate
from app.models.briefing import BriefingItemEntry, BriefingSection, DailyBriefingContent
from app.models.profile import UserProfile
from app.models.research import RecommendationAction
from app.models.technology import Category, utc_now
from app.prompts import load_prompt
from app.providers.base import BaseLLMProvider, LLMProviderError
from app.utils.cost_tracking import BudgetExhaustedError, CostTracker

logger = logging.getLogger(__name__)

_CATEGORY_SECTION_TITLES: dict[Category, str] = {
    Category.MODEL: "Important Model Developments",
    Category.OPEN_SOURCE: "Trending Open-Source Projects",
    Category.AGENT_FRAMEWORK: "Frameworks and Developer Tools",
    Category.DEVELOPER_TOOL: "Frameworks and Developer Tools",
    Category.INFRASTRUCTURE: "Frameworks and Developer Tools",
    Category.RESEARCH: "Research Developments",
}


def select_top_items(
    personalized_items: Sequence[PersonalizedCandidate],
    *,
    max_items: int = 10,
    min_selection_score: float = 50.0,
) -> list[PersonalizedCandidate]:
    """Select up to max_items non-ignored, deduplicated top developments."""
    eligible = [
        p
        for p in personalized_items
        if p.personalization.recommendation != RecommendationAction.IGNORE
        and p.selection_score >= min_selection_score
    ]
    ordered = sorted(
        eligible,
        key=lambda p: (
            -p.selection_score,
            -p.researched.ranked.final_score,
            p.researched.ranked.item.canonical_key,
        ),
    )

    selected: list[PersonalizedCandidate] = []
    seen_keys: set[str] = set()
    for cand in ordered:
        key = cand.researched.ranked.item.canonical_key
        if key in seen_keys:
            continue
        seen_keys.add(key)
        selected.append(cand)
        if len(selected) >= max_items:
            break
    return selected


def build_fallback_briefing(
    items: Sequence[PersonalizedCandidate | RankedCandidate],
    *,
    briefing_date: date,
    reason: str = "Generated from deterministic factual signals.",
) -> DailyBriefingContent:
    """Produce a grounded factual briefing without LLM generation."""
    if not items:
        return DailyBriefingContent(
            subject=f"AgentStorm Daily Intelligence — {briefing_date.isoformat()}",
            executive_summary=(
                "No developments cleared today's relevance and quality thresholds. "
                "Skipping noise rather than padding the report."
            ),
            sections=[],
            worth_exploring_today=[],
            fallback_used=True,
        )

    sections_by_title: dict[str, list[BriefingItemEntry]] = {}
    worth_exploring: list[str] = []

    for entry in items:
        if isinstance(entry, PersonalizedCandidate):
            ranked = entry.researched.ranked
            analysis = entry.researched.analysis
            pers = entry.personalization
            source_url = (
                entry.researched.verified_urls[0]
                if entry.researched.verified_urls
                else str(ranked.item.canonical_url or "")
            )
            what_happened = analysis.summary
            why_matters = analysis.problem_solved
            should_explore = f"{pers.recommendation.value.upper()}: {pers.reason}"
            rec = pers.recommendation
            related_projects = list(pers.related_projects)
            verified_facts = list(analysis.verified_facts[:3])
            caveats = list(analysis.limitations[:2])
        else:
            ranked = entry
            source_url = str(
                ranked.item.canonical_url
                or (ranked.observations[0].source_url if ranked.observations else "https://example.com")
            )
            what_happened = ranked.item.description or ranked.item.title
            why_matters = (
                f"Categorized as {ranked.item.category.value} ({ranked.development_type.value}) "
                f"with deterministic score {ranked.final_score:.1f}/100."
            )
            rec = (
                RecommendationAction.EXPERIMENT
                if ranked.tier == PriorityTier.HIGH_PRIORITY
                else RecommendationAction.EXPLORE
            )
            related_projects = list(ranked.matched_projects)
            matched_labels = ", ".join(ranked.matched_interests[:3]) or ranked.item.category.value
            should_explore = (
                f"{rec.value.upper()}: Matched interests {matched_labels}."
            )
            verified_facts = []
            if ranked.growth and ranked.growth.current_stars is not None:
                verified_facts.append(f"GitHub stars: {ranked.growth.current_stars}")
            if ranked.growth and ranked.growth.stars_delta is not None:
                verified_facts.append(f"Star delta: {ranked.growth.stars_delta:+d}")
            caveats = []

        if not source_url:
            continue

        sec_title = _CATEGORY_SECTION_TITLES.get(ranked.item.category, "Notable Developments")
        sections_by_title.setdefault(sec_title, []).append(
            BriefingItemEntry(
                canonical_key=ranked.item.canonical_key,
                title=ranked.item.title,
                what_happened=what_happened,
                why_it_matters=why_matters,
                should_explore=should_explore,
                recommendation=rec,
                related_projects=related_projects,
                source_url=source_url,
                development_type=ranked.development_type.value,
                verified_facts=verified_facts,
                caveats=caveats,
            )
        )
        if rec in {RecommendationAction.ADOPT, RecommendationAction.EXPERIMENT}:
            worth_exploring.append(f"{ranked.item.title} ({rec.value})")

    sections = [
        BriefingSection(title=title, items=entries)
        for title, entries in sections_by_title.items()
        if entries
    ]
    total_count = sum(len(s.items) for s in sections)
    return DailyBriefingContent(
        subject=f"AgentStorm Daily Intelligence — {briefing_date.isoformat()}",
        executive_summary=(
            f"Factual fallback briefing ({reason}). "
            f"Surfacing {total_count} verified high-signal developments."
        ),
        sections=sections,
        worth_exploring_today=worth_exploring[:5],
        fallback_used=True,
    )


def _build_briefing_prompt(
    selected: Sequence[PersonalizedCandidate],
    profile: UserProfile,
    briefing_date: date,
) -> str:
    payload_items = []
    for p in selected:
        r = p.researched
        ranked = r.ranked
        payload_items.append(
            {
                "canonical_key": ranked.item.canonical_key,
                "title": ranked.item.title,
                "category": ranked.item.category.value,
                "development_type": ranked.development_type.value,
                "verified_source_urls": r.verified_urls,
                "selection_score": p.selection_score,
                "research": r.analysis.model_dump(mode="json"),
                "personalization": p.personalization.model_dump(mode="json"),
            }
        )

    return "\n\n".join(
        [
            f"Generate the consolidated DailyBriefingContent JSON for {briefing_date.isoformat()}.",
            (
                f"Maximum items allowed: {len(selected)}. "
                "Only use canonical_keys and verified_source_urls present below."
            ),
            f"User projects: {[proj.name for proj in profile.projects]}",
            f"Preferred depth: {profile.preferred_depth}",
            f"Selected Items:\n{json.dumps(payload_items, indent=2)}",
        ]
    )


async def generate_briefing(
    selected: Sequence[PersonalizedCandidate],
    profile: UserProfile,
    provider: BaseLLMProvider,
    cost_tracker: CostTracker,
    *,
    fallback_candidates: Sequence[RankedCandidate] = (),
    now: datetime | None = None,
) -> DailyBriefingContent:
    """Generate a consolidated daily intelligence briefing or factual fallback."""
    ref_now = now or utc_now()
    local_date = ref_now.astimezone(ZoneInfo(profile.timezone)).date()

    if not selected:
        if fallback_candidates:
            return build_fallback_briefing(
                fallback_candidates,
                briefing_date=local_date,
                reason="LLM research unavailable; generated from top ranked discoveries",
            )
        return build_fallback_briefing(
            [],
            briefing_date=local_date,
            reason="No items met quality and relevance thresholds today",
        )

    try:
        cost_tracker.check_budget()
    except BudgetExhaustedError as exc:
        logger.warning("Briefing generation using fallback due to budget: %s", exc)
        cost_tracker.record_failure(
            stage="briefing",
            provider=provider.provider_name,
            model_name=provider.model_name,
            duration_ms=0,
            error_message=str(exc),
        )
        return build_fallback_briefing(selected, briefing_date=local_date, reason=str(exc))

    system_prompt = load_prompt("briefing")
    prompt = _build_briefing_prompt(selected, profile, local_date)

    try:
        result = await provider.generate(
            prompt,
            DailyBriefingContent,
            system_instruction=system_prompt,
            temperature=0.3,
        )
        cost_tracker.record_success(
            stage="briefing",
            provider=result.provider,
            model_name=result.model_name,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            duration_ms=result.duration_ms,
        )
    except LLMProviderError as exc:
        logger.warning("Briefing LLM call failed; falling back to factual report: %s", exc)
        cost_tracker.record_failure(
            stage="briefing",
            provider=provider.provider_name,
            model_name=provider.model_name,
            duration_ms=0,
            error_message=str(exc),
        )
        return build_fallback_briefing(
            selected,
            briefing_date=local_date,
            reason="Briefing generation fallback after LLM error",
        )

    if result.parsed is None:
        return build_fallback_briefing(
            selected,
            briefing_date=local_date,
            reason="Empty briefing response",
        )
    return result.parsed.model_copy(update={"fallback_used": False})


def render_briefing_markdown(content: DailyBriefingContent) -> str:
    """Render a DailyBriefingContent object into readable Markdown for CLI inspection."""
    lines = [
        f"# {content.subject}",
        "",
        "## Executive Summary",
        content.executive_summary,
        "",
    ]
    if content.fallback_used:
        lines.extend(["> Note: Generated using deterministic factual fallback.", ""])

    for section in content.sections:
        if not section.items:
            continue
        lines.extend([f"## {section.title}", ""])
        for entry in section.items:
            projects_note = (
                f" | Projects: {', '.join(entry.related_projects)}"
                if entry.related_projects
                else ""
            )
            lines.extend(
                [
                    (
                        f"### {entry.title} "
                        f"(`{entry.development_type}` | `{entry.recommendation.value}`"
                        f"{projects_note})"
                    ),
                    f"- **What happened:** {entry.what_happened}",
                    f"- **Why it matters:** {entry.why_it_matters}",
                    f"- **Should you explore it?** {entry.should_explore}",
                    f"- **Source:** {entry.source_url}",
                    "",
                ]
            )

    if content.worth_exploring_today:
        lines.extend(["## What Is Worth Exploring Today", ""])
        for item in content.worth_exploring_today:
            lines.append(f"- {item}")
        lines.append("")

    return "\n".join(lines).strip()
