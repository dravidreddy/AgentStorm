"""LLM-backed technical research engine for shortlisted candidates."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence

from pydantic import BaseModel, Field

from app.intelligence.ranking import PriorityTier, RankedCandidate
from app.models.research import ResearchAnalysis
from app.prompts import load_prompt, wrap_untrusted_block
from app.providers.base import BaseLLMProvider, LLMProviderError
from app.utils.cost_tracking import BudgetExhaustedError, CostTracker

logger = logging.getLogger(__name__)


class ResearchedCandidate(BaseModel):
    """Ranked candidate paired with source-backed LLM research output."""

    ranked: RankedCandidate
    analysis: ResearchAnalysis
    verified_urls: list[str] = Field(default_factory=list)


def collect_verified_urls(candidate: RankedCandidate) -> list[str]:
    """Collect every verified external URL associated with a candidate."""
    urls: list[str] = []
    if candidate.item.canonical_url is not None:
        urls.append(str(candidate.item.canonical_url))
    for obs in candidate.observations:
        u = str(obs.source_url)
        if u not in urls:
            urls.append(u)
    for raw_url in candidate.item.metadata.get("source_urls") or []:
        if (
            isinstance(raw_url, str)
            and raw_url.startswith(("http://", "https://"))
            and raw_url not in urls
        ):
            urls.append(raw_url)
    return urls


def _build_research_prompt(
    candidate: RankedCandidate,
    primary_doc: str | None,
    verified_urls: list[str],
) -> str:
    item = candidate.item
    metrics_snapshot = {
        "category": item.category.value,
        "development_type": candidate.development_type.value,
        "published_at": item.published_at.isoformat() if item.published_at else None,
        "first_seen_at": item.first_seen_at.isoformat(),
        "is_new_release": item.is_new_release,
        "is_major_update": item.is_major_update,
        "author": item.author,
        "tags": item.tags[:15],
        "verified_urls": verified_urls,
        "latest_release": item.metadata.get("latest_release"),
        "pipeline_tag": item.metadata.get("pipeline_tag"),
        "library_name": item.metadata.get("library_name"),
        "observations": [
            {"source": o.source_name, "url": str(o.source_url), "metrics": o.source_metrics}
            for o in candidate.observations
        ],
        "growth": candidate.growth.model_dump(mode="json") if candidate.growth else None,
    }

    sections = [
        (
            "Analyze the following technology candidate and return a structured "
            "ResearchAnalysis JSON object."
        ),
        f"Trusted system metrics:\n{json.dumps(metrics_snapshot, indent=2)}",
        wrap_untrusted_block(
            "title_and_description",
            f"Title: {item.title}\nDescription: {item.description or 'N/A'}",
            max_chars=2000,
        ),
    ]
    if primary_doc:
        sections.append(wrap_untrusted_block("primary_documentation", primary_doc, max_chars=4000))
    return "\n\n".join(sections)


async def research_candidates(
    ranked_candidates: Sequence[RankedCandidate],
    provider: BaseLLMProvider,
    cost_tracker: CostTracker,
    *,
    max_items: int = 20,
    enriched_docs: dict[str, str] | None = None,
) -> list[ResearchedCandidate]:
    """Research top non-ignored candidates within the daily LLM cost budget."""
    eligible = [
        c
        for c in ranked_candidates
        if c.excluded_reason is None and c.tier != PriorityTier.IGNORE
    ][:max_items]

    if not eligible:
        return []

    system_prompt = load_prompt("research")
    docs = enriched_docs or {}
    researched: list[ResearchedCandidate] = []

    for cand in eligible:
        try:
            cost_tracker.check_budget()
        except BudgetExhaustedError as exc:
            logger.warning("Stopping research early due to budget cap: %s", exc)
            cost_tracker.record_failure(
                stage="research",
                provider=provider.provider_name,
                model_name=provider.model_name,
                duration_ms=0,
                error_message=str(exc),
            )
            break

        verified_urls = collect_verified_urls(cand)
        prompt = _build_research_prompt(cand, docs.get(cand.item.canonical_key), verified_urls)

        try:
            result = await provider.generate(
                prompt,
                ResearchAnalysis,
                system_instruction=system_prompt,
                temperature=0.2,
            )
            cost_tracker.record_success(
                stage="research",
                provider=result.provider,
                model_name=result.model_name,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                duration_ms=result.duration_ms,
            )
        except LLMProviderError as exc:
            logger.warning("Research LLM call failed for %s: %s", cand.item.canonical_key, exc)
            cost_tracker.record_failure(
                stage="research",
                provider=provider.provider_name,
                model_name=provider.model_name,
                duration_ms=0,
                error_message=str(exc),
            )
            continue

        analysis = result.parsed
        if analysis is None:
            continue

        # Restrict supporting_sources strictly to verified URLs for this item
        allowed_set = set(verified_urls)
        clean_sources = [u for u in analysis.supporting_sources if u in allowed_set]
        if not clean_sources and verified_urls:
            clean_sources = [verified_urls[0]]
        analysis = analysis.model_copy(update={"supporting_sources": clean_sources})

        researched.append(
            ResearchedCandidate(
                ranked=cand,
                analysis=analysis,
                verified_urls=verified_urls,
            )
        )

    logger.info(
        "Research complete: analyzed=%d/%d cost=$%.6f",
        len(researched),
        len(eligible),
        cost_tracker.total_cost_usd,
    )
    return researched
