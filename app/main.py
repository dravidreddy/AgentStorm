"""AgentStorm application entry point (Milestones 1-5)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx

from app.collectors import build_collectors, collect_all_sources
from app.config import AppConfig, ConfigurationError, load_app_config
from app.database import (
    BriefingRepository,
    DatabaseClient,
    DatabaseError,
    ExecutionRepository,
    MigrationError,
    TechnologyRepository,
    UserProfileRepository,
    apply_migrations,
)
from app.intelligence import (
    PriorityTier,
    RankedCandidate,
    RankingInput,
    ValidatedBriefing,
    enrich_candidates,
    generate_briefing,
    personalize_candidates,
    rank_candidates,
    render_briefing_markdown,
    research_candidates,
    review_and_validate_briefing,
    select_top_items,
)
from app.models import ExecutionRecord, TechnologyStatus, UserProfile
from app.models.technology import utc_now
from app.notifications import ResendEmailNotifier, deliver_briefing
from app.processing import (
    compute_growth_by_item,
    enrich_item_classification,
    persist_collected_items,
)
from app.providers import BaseLLMProvider, GeminiProvider
from app.utils.cost_tracking import CostTracker
from app.utils.logging import configure_logging

logger = logging.getLogger("agentstorm.main")


@dataclass(frozen=True)
class IntelligenceOutcome:
    """Result bundle produced by Milestone 4 intelligence execution."""

    execution_id: str
    profile: UserProfile
    briefing_date: date
    validated: ValidatedBriefing
    selected_item_ids: list[UUID]


def create_database_client(config: AppConfig) -> DatabaseClient:
    """Construct a DatabaseClient from validated runtime settings."""
    dsn = config.settings.get_database_url()
    return DatabaseClient(
        dsn=dsn,
        min_size=config.settings.db_pool_min_size,
        max_size=config.settings.db_pool_max_size,
        command_timeout=config.settings.db_command_timeout_seconds,
        statement_cache_size=config.settings.effective_statement_cache_size(),
    )


def create_llm_provider(config: AppConfig) -> BaseLLMProvider:
    """Construct the configured LLM provider."""
    provider_name = config.settings.llm_provider.strip().lower()
    if provider_name == "gemini":
        return GeminiProvider(
            api_key=config.settings.get_llm_api_key(),
            model_name=config.settings.llm_model,
            max_retries=config.settings.llm_max_retries,
            thinking_budget=config.settings.llm_thinking_budget,
        )
    raise ConfigurationError(f"Unsupported LLM_PROVIDER: {config.settings.llm_provider}")


def create_email_notifier(config: AppConfig) -> ResendEmailNotifier:
    """Construct the Resend email notifier from validated settings."""
    return ResendEmailNotifier(
        api_key=config.settings.get_resend_api_key(),
        from_email=config.settings.get_email_from(),
        max_retries=config.settings.email_max_retries,
    )


async def _load_effective_profile(
    config: AppConfig,
    profile_repo: UserProfileRepository,
) -> UserProfile:
    db_profile = await profile_repo.get_primary_profile()
    if db_profile is not None:
        return db_profile
    logger.warning(
        "No user_profile row found in DB; falling back to YAML interests config for ranking."
    )
    return UserProfile(
        interests=config.interests.interests,
        preferred_categories=config.interests.preferred_categories,
        projects=config.interests.projects,
        preferred_depth=config.interests.preferred_depth,
        excluded_topics=config.interests.excluded_topics,
        timezone=config.settings.app_timezone,
        email=config.settings.user_email or "local@agentstorm.invalid",
    )


async def run_ranking_stage(
    client: DatabaseClient,
    config: AppConfig,
    *,
    candidate_limit: int = 500,
    top_n: int = 20,
    log_top: bool = True,
) -> tuple[UserProfile, list[RankedCandidate]]:
    """Load persisted items, snapshots, and profile, then rank deterministically."""
    tech_repo = TechnologyRepository(client)
    profile_repo = UserProfileRepository(client)

    profile = await _load_effective_profile(config, profile_repo)
    items = await tech_repo.list_recent(limit=candidate_limit)
    item_ids = [item.id for item in items if item.id is not None]

    obs_by_item = await tech_repo.list_observations_for_items(item_ids)
    snaps_by_item = await tech_repo.get_snapshots_for_items(item_ids)
    growth_by_item = compute_growth_by_item(snaps_by_item)

    now = utc_now()
    ranking_inputs: list[RankingInput] = []
    for item in items:
        if item.id is None:
            continue
        item_obs = obs_by_item.get(item.id, [])
        item_growth = growth_by_item.get(item.id)
        enriched = enrich_item_classification(
            item,
            source_names=[o.source_name for o in item_obs],
            stars_delta=item_growth.stars_delta if item_growth else None,
            downloads_delta=item_growth.downloads_delta if item_growth else None,
            now=now,
        )
        ranking_inputs.append(
            RankingInput(item=enriched, observations=item_obs, growth=item_growth)
        )

    ranked = rank_candidates(ranking_inputs, profile, config.scoring, now=now)
    tier_counts = {tier.value: 0 for tier in PriorityTier}
    for cand in ranked:
        tier_counts[cand.tier.value] += 1

    logger.info(
        "Ranking complete: evaluated=%d high_priority=%d worth_including=%d "
        "research_selectively=%d ignore=%d",
        len(ranked),
        tier_counts[PriorityTier.HIGH_PRIORITY.value],
        tier_counts[PriorityTier.WORTH_INCLUDING.value],
        tier_counts[PriorityTier.RESEARCH_SELECTIVELY.value],
        tier_counts[PriorityTier.IGNORE.value],
    )

    if log_top:
        for idx, cand in enumerate(ranked[:top_n], start=1):
            logger.info(
                "Rank #%02d | score=%.2f tier=%s cat=%s type=%s | %s (projects=%s)",
                idx,
                cand.final_score,
                cand.tier.value,
                cand.item.category.value,
                cand.development_type.value,
                cand.item.title,
                cand.matched_projects or "-",
            )

    return profile, ranked[:top_n]


async def run_intelligence_stage(
    client: DatabaseClient,
    config: AppConfig,
    *,
    provider: BaseLLMProvider | None = None,
    top_research_limit: int | None = None,
    items_collected_count: int = 0,
) -> IntelligenceOutcome:
    """Execute Milestone 4 enrichment, research, personalization, briefing, and quality check."""
    execution_id = f"exec-{uuid4().hex[:12]}"
    exec_repo = ExecutionRepository(client)
    exec_record = ExecutionRecord(
        execution_id=execution_id,
        status="running",
        items_collected=items_collected_count,
        metadata={"app_env": config.settings.app_env.value},
    )
    await exec_repo.start_execution(exec_record)

    research_limit = top_research_limit or config.settings.max_research_items
    cost_tracker = CostTracker(
        max_daily_cost_usd=config.settings.max_daily_cost_usd,
        execution_id=execution_id,
    )

    try:
        llm = provider or create_llm_provider(config)
        profile, top_candidates = await run_ranking_stage(
            client,
            config,
            top_n=research_limit,
            log_top=False,
        )

        shortlisted = [
            c
            for c in top_candidates
            if c.excluded_reason is None and c.tier != PriorityTier.IGNORE
        ][:research_limit]

        timeout = httpx.Timeout(config.settings.http_timeout_seconds)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as http_client:
            enriched_docs = await enrich_candidates(
                shortlisted,
                http_client,
                github_token=config.settings.get_github_token(),
                hf_token=config.settings.get_huggingface_token(),
            )

        researched = await research_candidates(
            shortlisted,
            llm,
            cost_tracker,
            max_items=research_limit,
            enriched_docs=enriched_docs,
        )
        personalized = await personalize_candidates(researched, profile, llm, cost_tracker)
        selected = select_top_items(
            personalized,
            max_items=config.settings.max_daily_items,
        )
        fallback_ranked = (
            shortlisted[: config.settings.max_daily_items] if not researched else []
        )
        now = utc_now()
        draft = await generate_briefing(
            selected,
            profile,
            llm,
            cost_tracker,
            fallback_candidates=fallback_ranked,
            now=now,
        )
        validated = await review_and_validate_briefing(
            draft,
            selected or fallback_ranked,
            llm,
            cost_tracker,
            max_items=config.settings.max_daily_items,
        )

        researched_ids = [
            r.ranked.item.id for r in researched if r.ranked.item.id is not None
        ]
        selected_ids = [
            s.researched.ranked.item.id
            for s in selected
            if s.researched.ranked.item.id is not None
        ]
        if not selected_ids and fallback_ranked:
            selected_ids = [c.item.id for c in fallback_ranked if c.item.id is not None]

        async with client.transaction() as conn:
            await exec_repo.record_llm_usage_batch(cost_tracker.records, conn=conn)
            await exec_repo.update_technology_statuses(
                researched_ids,
                TechnologyStatus.RESEARCHED,
                conn=conn,
            )
            await exec_repo.finish_execution(
                exec_record.model_copy(
                    update={
                        "finished_at": utc_now(),
                        "status": "completed",
                        "items_selected": len(selected_ids),
                        "total_cost_usd": cost_tracker.total_cost_usd,
                        "metadata": {
                            "fallback_used": validated.content.fallback_used,
                            "approved": validated.approved,
                            "input_tokens": cost_tracker.total_input_tokens,
                            "output_tokens": cost_tracker.total_output_tokens,
                            "deterministic_issues": validated.deterministic_issues,
                        },
                    }
                ),
                conn=conn,
            )

        local_date = now.astimezone(ZoneInfo(profile.timezone)).date()
        logger.info(
            "Intelligence complete: execution=%s researched=%d selected=%d approved=%s "
            "fallback=%s tokens_in=%d tokens_out=%d cost=$%.6f",
            execution_id,
            len(researched),
            len(selected_ids),
            validated.approved,
            validated.content.fallback_used,
            cost_tracker.total_input_tokens,
            cost_tracker.total_output_tokens,
            cost_tracker.total_cost_usd,
        )
        return IntelligenceOutcome(
            execution_id=execution_id,
            profile=profile,
            briefing_date=local_date,
            validated=validated,
            selected_item_ids=selected_ids,
        )
    except Exception as exc:
        try:
            async with client.transaction() as conn:
                await exec_repo.record_llm_usage_batch(cost_tracker.records, conn=conn)
                await exec_repo.finish_execution(
                    exec_record.model_copy(
                        update={
                            "finished_at": utc_now(),
                            "status": "failed",
                            "total_cost_usd": cost_tracker.total_cost_usd,
                            "error_summary": f"{type(exc).__name__}: {exc}"[:500],
                        }
                    ),
                    conn=conn,
                )
        except Exception:
            logger.exception("Failed to record execution failure for %s", execution_id)
        raise


async def run_bootstrap(
    *,
    config: AppConfig | None = None,
    db_client: DatabaseClient | None = None,
    config_only: bool = False,
    check_only: bool = False,
    migrate: bool = False,
    collect: bool = False,
    rank: bool = False,
    briefing: bool = False,
    send_email: bool = False,
    run_daily: bool = False,
    force_resend: bool = False,
    since_hours: int = 24,
    top_n: int = 20,
) -> int:
    """Validate config, check DB, and execute selected pipeline stages."""
    try:
        resolved_config = config or load_app_config()
    except ConfigurationError as exc:
        configure_logging()
        logger.error("Configuration error: %s", exc)
        return 1

    configure_logging(
        level=resolved_config.settings.log_level,
        secrets=resolved_config.settings.secrets_to_redact(),
    )

    logger.info(
        "AgentStorm configuration loaded (env=%s, timezone=%s, interests=%d, projects=%d)",
        resolved_config.settings.app_env.value,
        resolved_config.settings.app_timezone,
        len(resolved_config.interests.interests),
        len(resolved_config.interests.projects),
    )

    if config_only:
        logger.info("Configuration-only check succeeded.")
        return 0

    if run_daily:
        migrate = True
        collect = True
        briefing = True
        send_email = True

    try:
        client = db_client or create_database_client(resolved_config)
    except ConfigurationError as exc:
        logger.error("Database configuration missing: %s", exc)
        return 1

    try:
        async with client:
            healthy = await client.health_check()
            if not healthy:
                logger.error("Database health check returned unexpected result.")
                return 1
            logger.info("PostgreSQL connection healthy (%s)", client.redacted_dsn)

            if check_only and not (migrate or collect or rank or briefing or send_email):
                return 0

            if migrate:
                applied = await apply_migrations(client)
                if applied:
                    logger.info("Applied migrations: %s", ", ".join(applied))
                else:
                    logger.info("Database schema is up to date.")

            collected_count = 0
            if collect:
                since = utc_now() - timedelta(hours=since_hours)
                timeout = httpx.Timeout(resolved_config.settings.http_timeout_seconds)
                async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as http_client:
                    collectors = build_collectors(resolved_config, http_client)
                    summary = await collect_all_sources(collectors, since)

                collected_count = len(summary.items)
                logger.info(
                    "Collection complete: total_items=%d succeeded=%s failed=%s",
                    collected_count,
                    summary.succeeded_sources,
                    summary.failed_sources,
                )

                if not summary.succeeded_sources:
                    logger.error("All collectors failed; aborting persistence.")
                    return 1

                repo = TechnologyRepository(client)
                existing_recent = await repo.list_recent(limit=250)
                persisted = await persist_collected_items(
                    client,
                    repo,
                    summary.items,
                    existing_items=existing_recent,
                )
                logger.info(
                    "Persisted discoveries: items=%d observations=%d snapshots=%d merged=%d",
                    persisted.items_upserted,
                    persisted.observations_saved,
                    persisted.snapshots_saved,
                    persisted.merged_duplicates,
                )

            if rank and not briefing:
                await run_ranking_stage(client, resolved_config, top_n=top_n)

            if briefing or send_email:
                outcome = await run_intelligence_stage(
                    client,
                    resolved_config,
                    top_research_limit=top_n,
                    items_collected_count=collected_count,
                )
                if not send_email:
                    print(render_briefing_markdown(outcome.validated.content))
                else:
                    notifier = create_email_notifier(resolved_config)
                    briefing_repo = BriefingRepository(client)
                    recipient = (
                        resolved_config.settings.user_email or outcome.profile.email
                    )
                    if not recipient or recipient.endswith(".invalid"):
                        raise ConfigurationError(
                            "USER_EMAIL must be configured with a valid recipient email address."
                        )

                    delivery = await deliver_briefing(
                        client,
                        briefing_repo,
                        notifier,
                        briefing_date=outcome.briefing_date,
                        user_id=outcome.profile.id,
                        recipient_email=recipient,
                        content=outcome.validated.content,
                        selected_item_ids=outcome.selected_item_ids,
                        execution_id=outcome.execution_id,
                        timezone_name=outcome.profile.timezone,
                        force_resend=force_resend,
                    )
                    if delivery.sent and outcome.selected_item_ids:
                        exec_repo = ExecutionRepository(client)
                        await exec_repo.update_technology_statuses(
                            outcome.selected_item_ids,
                            TechnologyStatus.BRIEFED,
                        )
                    if not delivery.sent and not delivery.skipped_duplicate:
                        logger.error("Daily email delivery failed: %s", delivery.error_message)
                        return 1
    except (ConfigurationError, DatabaseError, MigrationError) as exc:
        logger.error("Execution failed: %s", exc)
        return 1

    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for AgentStorm pipeline execution."""
    parser = argparse.ArgumentParser(description="AgentStorm CLI")
    parser.add_argument(
        "--config-only",
        action="store_true",
        help="Validate environment and YAML configuration without connecting to PostgreSQL.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate configuration and PostgreSQL connectivity, then exit.",
    )
    parser.add_argument(
        "--migrate",
        action="store_true",
        help="Apply pending SQL migrations on startup.",
    )
    parser.add_argument(
        "--collect",
        action="store_true",
        help="Run Milestone 2 data collectors and persist normalized items and snapshots.",
    )
    parser.add_argument(
        "--rank",
        action="store_true",
        help="Run Milestone 3 categorization, historical growth comparison, and ranking.",
    )
    parser.add_argument(
        "--briefing",
        action="store_true",
        help="Run Milestone 4 AI research, personalization, briefing, and quality check.",
    )
    parser.add_argument(
        "--send-email",
        action="store_true",
        help="Persist generated briefing and deliver email via Resend.",
    )
    parser.add_argument(
        "--run-daily",
        action="store_true",
        help="Run the complete daily pipeline (migrate, collect, rank, AI briefing, email).",
    )
    parser.add_argument(
        "--force-resend",
        action="store_true",
        help="Bypass daily duplicate protection to re-send today's briefing manually.",
    )
    parser.add_argument(
        "--since-hours",
        type=int,
        default=24,
        help="Lookback window in hours for collection (default: 24).",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=20,
        help="Number of top-ranked candidates to display or research (default: 20).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Running with no flags executes the full daily pipeline."""
    args = parse_args(argv)
    no_stage_flags = not any(
        [
            args.config_only,
            args.check,
            args.migrate,
            args.collect,
            args.rank,
            args.briefing,
            args.send_email,
            args.run_daily,
        ]
    )
    return asyncio.run(
        run_bootstrap(
            config_only=args.config_only,
            check_only=args.check,
            migrate=args.migrate,
            collect=args.collect,
            rank=args.rank,
            briefing=args.briefing,
            send_email=args.send_email,
            run_daily=args.run_daily or no_stage_flags,
            force_resend=args.force_resend,
            since_hours=args.since_hours,
            top_n=args.top,
        )
    )


if __name__ == "__main__":
    sys.exit(main())
