"""Briefing quality validation and LLM review gate."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence

from pydantic import BaseModel, Field

from app.intelligence.personalization import PersonalizedCandidate
from app.intelligence.ranking import RankedCandidate
from app.models.briefing import BriefingSection, DailyBriefingContent, QualityReviewResult
from app.processing.normalizer import normalize_url
from app.prompts import load_prompt
from app.providers.base import BaseLLMProvider, LLMProviderError
from app.utils.cost_tracking import BudgetExhaustedError, CostTracker

logger = logging.getLogger(__name__)


class ValidatedBriefing(BaseModel):
    """Final validated briefing and quality check telemetry."""

    content: DailyBriefingContent
    approved: bool
    deterministic_issues: list[str] = Field(default_factory=list)
    llm_review: QualityReviewResult | None = None


def _extract_candidate_meta(
    candidate: PersonalizedCandidate | RankedCandidate,
) -> tuple[str, str, list[str], set[str]]:
    if isinstance(candidate, PersonalizedCandidate):
        return (
            candidate.researched.ranked.item.canonical_key,
            candidate.researched.ranked.item.title,
            candidate.researched.verified_urls,
            set(candidate.personalization.related_projects),
        )
    urls: list[str] = []
    if candidate.item.canonical_url is not None:
        urls.append(str(candidate.item.canonical_url))
    for obs in candidate.observations:
        u = str(obs.source_url)
        if u not in urls:
            urls.append(u)
    return candidate.item.canonical_key, candidate.item.title, urls, set(candidate.matched_projects)


def validate_briefing_deterministic(
    draft: DailyBriefingContent,
    selected: Sequence[PersonalizedCandidate | RankedCandidate],
    *,
    max_items: int = 10,
) -> tuple[DailyBriefingContent, list[str]]:
    """Enforce hard factual attribution, deduplication, and size limits."""
    issues: list[str] = []
    meta_by_key: dict[str, tuple[list[str], set[str]]] = {}
    key_by_url: dict[str, str] = {}
    key_by_title: dict[str, str] = {}

    for candidate in selected:
        key, title, urls, valid_projects = _extract_candidate_meta(candidate)
        meta_by_key[key] = (urls, valid_projects)
        key_by_title[title.strip().lower()] = key
        for url in urls:
            key_by_url[url] = key
            norm = normalize_url(url)
            if norm:
                key_by_url[norm] = key

    seen_keys: set[str] = set()
    clean_sections: list[BriefingSection] = []
    kept_count = 0

    for section in draft.sections:
        clean_items = []
        for entry in section.items:
            if kept_count >= max_items:
                issues.append(f"Trimmed '{entry.title}' to enforce max_items={max_items}.")
                continue

            resolved_key = entry.canonical_key if entry.canonical_key in meta_by_key else None
            if resolved_key is None:
                norm_entry_url = normalize_url(entry.source_url)
                resolved_key = key_by_url.get(entry.source_url) or (
                    key_by_url.get(norm_entry_url) if norm_entry_url else None
                )
            if resolved_key is None:
                resolved_key = key_by_title.get(entry.title.strip().lower())
            if resolved_key is None:
                issues.append(
                    f"Removed unverified item '{entry.title}' not present in selected candidates."
                )
                continue

            if resolved_key in seen_keys:
                issues.append(f"Removed duplicate canonical item '{resolved_key}'.")
                continue
            seen_keys.add(resolved_key)

            allowed_urls, valid_projects = meta_by_key[resolved_key]

            fixed_url = entry.source_url
            if allowed_urls and fixed_url not in allowed_urls:
                issues.append(
                    f"Replaced unverified source_url on '{entry.title}' with '{allowed_urls[0]}'."
                )
                fixed_url = allowed_urls[0]

            clean_projects = [proj for proj in entry.related_projects if proj in valid_projects]
            clean_items.append(
                entry.model_copy(
                    update={
                        "canonical_key": resolved_key,
                        "source_url": fixed_url,
                        "related_projects": clean_projects,
                    }
                )
            )
            kept_count += 1

        if clean_items:
            clean_sections.append(BriefingSection(title=section.title, items=clean_items))

    cleaned = draft.model_copy(update={"sections": clean_sections})
    return cleaned, issues


async def review_and_validate_briefing(
    draft: DailyBriefingContent,
    selected: Sequence[PersonalizedCandidate | RankedCandidate],
    provider: BaseLLMProvider,
    cost_tracker: CostTracker,
    *,
    max_items: int = 10,
) -> ValidatedBriefing:
    """Run deterministic validation, optional LLM quality review, and final hard validation."""
    pre_cleaned, pre_issues = validate_briefing_deterministic(
        draft,
        selected,
        max_items=max_items,
    )

    personalized_selected = [c for c in selected if isinstance(c, PersonalizedCandidate)]
    if not personalized_selected or pre_cleaned.fallback_used:
        return ValidatedBriefing(
            content=pre_cleaned,
            approved=True,
            deterministic_issues=pre_issues,
            llm_review=None,
        )

    llm_review: QualityReviewResult | None = None
    try:
        cost_tracker.check_budget()
        system_prompt = load_prompt("quality_review")
        evidence_payload = [
            {
                "canonical_key": p.researched.ranked.item.canonical_key,
                "title": p.researched.ranked.item.title,
                "development_type": p.researched.ranked.development_type.value,
                "verified_urls": p.researched.verified_urls,
                "verified_facts": p.researched.analysis.verified_facts,
                "limitations": p.researched.analysis.limitations,
                "recommendation": p.personalization.recommendation.value,
                "related_projects": p.personalization.related_projects,
            }
            for p in personalized_selected
        ]
        prompt = "\n\n".join(
            [
                (
                    "Review this draft briefing strictly against the source evidence "
                    "and return QualityReviewResult JSON."
                ),
                f"Source Evidence:\n{json.dumps(evidence_payload, indent=2)}",
                f"Draft Briefing:\n{pre_cleaned.model_dump_json(indent=2)}",
            ]
        )
        resp = await provider.generate(
            prompt,
            QualityReviewResult,
            system_instruction=system_prompt,
            temperature=0.1,
        )
        cost_tracker.record_success(
            stage="quality_review",
            provider=resp.provider,
            model_name=resp.model_name,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            duration_ms=resp.duration_ms,
        )
        llm_review = resp.parsed
    except BudgetExhaustedError as exc:
        logger.warning("Skipping LLM quality review due to budget cap: %s", exc)
        cost_tracker.record_failure(
            stage="quality_review",
            provider=provider.provider_name,
            model_name=provider.model_name,
            duration_ms=0,
            error_message=str(exc),
        )
    except LLMProviderError as exc:
        logger.warning("Quality review LLM call failed; keeping deterministic check: %s", exc)
        cost_tracker.record_failure(
            stage="quality_review",
            provider=provider.provider_name,
            model_name=provider.model_name,
            duration_ms=0,
            error_message=str(exc),
        )

    final_candidate = pre_cleaned
    all_issues = list(pre_issues)
    if llm_review is not None and llm_review.revised_briefing is not None:
        # Never let LLM revisions wipe out valid items or bypass source verification
        revised_candidate, post_issues = validate_briefing_deterministic(
            llm_review.revised_briefing.model_copy(
                update={"fallback_used": pre_cleaned.fallback_used}
            ),
            selected,
            max_items=max_items,
        )
        all_issues.extend(post_issues)
        if any(s.items for s in revised_candidate.sections) or not any(
            s.items for s in pre_cleaned.sections
        ):
            final_candidate = revised_candidate
        else:
            all_issues.append(
                "Ignored empty revised_briefing from reviewer to preserve valid draft items."
            )

    # If the draft ended up empty when selected items existed, fall back safely
    if personalized_selected and not any(s.items for s in final_candidate.sections):
        from app.intelligence.briefing import build_fallback_briefing

        all_issues.append(
            "Draft contained zero valid items after verification; used factual fallback."
        )
        briefing_date = personalized_selected[0].researched.ranked.item.first_seen_at.date()
        final_candidate = build_fallback_briefing(
            personalized_selected,
            briefing_date=briefing_date,
            reason="Recovered via deterministic quality gate",
        )

    approved = llm_review.approved if llm_review is not None else True
    return ValidatedBriefing(
        content=final_candidate,
        approved=approved,
        deterministic_issues=all_issues,
        llm_review=llm_review,
    )
