"""Personalization engine mapping researched items to user interests and projects."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence

from pydantic import BaseModel, Field

from app.intelligence.research import ResearchedCandidate
from app.models.profile import UserProfile
from app.models.research import PersonalizationResult, RecommendationAction
from app.prompts import load_prompt, wrap_untrusted_block
from app.providers.base import BaseLLMProvider, LLMProviderError
from app.utils.cost_tracking import BudgetExhaustedError, CostTracker

logger = logging.getLogger(__name__)


class PersonalizedCandidate(BaseModel):
    """Researched candidate augmented with user-specific relevance and recommendation."""

    researched: ResearchedCandidate
    personalization: PersonalizationResult
    selection_score: float = Field(ge=0.0, le=100.0)


def _compute_selection_score(
    candidate: ResearchedCandidate,
    personalization: PersonalizationResult,
) -> float:
    combined = (
        0.45 * candidate.ranked.final_score
        + 0.30 * personalization.interest_relevance
        + 0.15 * personalization.project_relevance
        + 0.10 * personalization.learning_value
    )
    return round(max(0.0, min(100.0, combined)), 2)


def _deterministic_fallback_personalization(
    candidate: ResearchedCandidate,
) -> PersonalizationResult:
    ranked = candidate.ranked
    rel = int(round(ranked.breakdown.personal_relevance))
    proj_rel = min(100, len(ranked.matched_projects) * 45) if ranked.matched_projects else 20
    learning = int(round(ranked.breakdown.technical_usefulness))

    if ranked.excluded_reason is not None or ranked.final_score < 50:
        rec = RecommendationAction.IGNORE
    elif ranked.matched_projects and ranked.final_score >= 70:
        rec = RecommendationAction.EXPERIMENT
    else:
        rec = RecommendationAction.EXPLORE

    interests_text = ", ".join(ranked.matched_interests[:3]) or ranked.item.category.value
    projects_text = (
        f" Relevant to {', '.join(ranked.matched_projects)}."
        if ranked.matched_projects
        else ""
    )
    return PersonalizationResult(
        technology=ranked.item.title,
        interest_relevance=rel,
        project_relevance=proj_rel,
        learning_value=learning,
        related_projects=list(ranked.matched_projects),
        recommendation=rec,
        reason=f"Matched profile focus on {interests_text}.{projects_text}",
    )


def _build_personalization_prompt(
    candidate: ResearchedCandidate,
    profile: UserProfile,
) -> str:
    profile_payload = {
        "interests": profile.interests,
        "preferred_categories": [c.value for c in profile.preferred_categories],
        "preferred_depth": profile.preferred_depth,
        "excluded_topics": profile.excluded_topics,
        "projects": [
            {
                "name": p.name,
                "description": p.description,
                "technologies": p.technologies,
            }
            for p in profile.projects
        ],
    }
    research_payload = candidate.analysis.model_dump(mode="json")
    return "\n\n".join(
        [
            (
                "Evaluate this researched technology for the user profile below "
                "and return PersonalizationResult JSON."
            ),
            f"User Profile:\n{json.dumps(profile_payload, indent=2)}",
            f"Development Metadata:\ncanonical_key={candidate.ranked.item.canonical_key}\n"
            f"category={candidate.ranked.item.category.value}\n"
            f"development_type={candidate.ranked.development_type.value}\n"
            f"deterministic_score={candidate.ranked.final_score}",
            wrap_untrusted_block(
                "research_summary",
                f"Title: {candidate.ranked.item.title}\n{json.dumps(research_payload, indent=2)}",
                max_chars=3500,
            ),
        ]
    )


async def personalize_candidates(
    researched_items: Sequence[ResearchedCandidate],
    profile: UserProfile,
    provider: BaseLLMProvider,
    cost_tracker: CostTracker,
) -> list[PersonalizedCandidate]:
    """Evaluate personalized relevance for each researched item with budget-safe fallback."""
    if not researched_items:
        return []

    system_prompt = load_prompt("personalization")
    valid_project_names = {p.name for p in profile.projects}
    personalized: list[PersonalizedCandidate] = []
    budget_hit = False

    for cand in researched_items:
        result_obj: PersonalizationResult | None = None

        if not budget_hit:
            try:
                cost_tracker.check_budget()
                prompt = _build_personalization_prompt(cand, profile)
                llm_resp = await provider.generate(
                    prompt,
                    PersonalizationResult,
                    system_instruction=system_prompt,
                    temperature=0.2,
                )
                cost_tracker.record_success(
                    stage="personalization",
                    provider=llm_resp.provider,
                    model_name=llm_resp.model_name,
                    input_tokens=llm_resp.input_tokens,
                    output_tokens=llm_resp.output_tokens,
                    duration_ms=llm_resp.duration_ms,
                )
                result_obj = llm_resp.parsed
            except BudgetExhaustedError as exc:
                budget_hit = True
                logger.warning("Personalization switching to deterministic fallback: %s", exc)
                cost_tracker.record_failure(
                    stage="personalization",
                    provider=provider.provider_name,
                    model_name=provider.model_name,
                    duration_ms=0,
                    error_message=str(exc),
                )
            except LLMProviderError as exc:
                logger.warning(
                    "Personalization LLM failed for %s; using deterministic fallback: %s",
                    cand.ranked.item.canonical_key,
                    exc,
                )
                cost_tracker.record_failure(
                    stage="personalization",
                    provider=provider.provider_name,
                    model_name=provider.model_name,
                    duration_ms=0,
                    error_message=str(exc),
                )

        if result_obj is None:
            result_obj = _deterministic_fallback_personalization(cand)
        else:
            # Guard against hallucinated project names
            filtered_projects = [
                name for name in result_obj.related_projects if name in valid_project_names
            ]
            result_obj = result_obj.model_copy(
                update={
                    "technology": cand.ranked.item.title,
                    "related_projects": filtered_projects,
                }
            )

        personalized.append(
            PersonalizedCandidate(
                researched=cand,
                personalization=result_obj,
                selection_score=_compute_selection_score(cand, result_obj),
            )
        )

    logger.info(
        "Personalization complete: evaluated=%d cost=$%.6f",
        len(personalized),
        cost_tracker.total_cost_usd,
    )
    return personalized
