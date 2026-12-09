"""Seed or update the initial personal user_profile row in Supabase PostgreSQL."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from app.config import ConfigurationError, load_app_config
from app.database import DatabaseError, MigrationError, UserProfileRepository, apply_migrations
from app.main import create_database_client
from app.models.profile import UserProfile
from app.utils.logging import configure_logging

logger = logging.getLogger("agentstorm.seed_profile")


async def seed_profile(*, migrate: bool = True) -> int:
    """Load interests config + USER_EMAIL and upsert into user_profile."""
    try:
        config = load_app_config()
    except ConfigurationError as exc:
        configure_logging()
        logger.error("Configuration error: %s", exc)
        return 1

    secrets = config.settings.secrets_to_redact()
    if config.settings.user_email:
        secrets.append(config.settings.user_email)
    configure_logging(level=config.settings.log_level, secrets=secrets)

    if not config.settings.user_email:
        logger.error(
            "USER_EMAIL is not configured. Set USER_EMAIL in .env or environment variables."
        )
        return 1

    try:
        profile = UserProfile(
            interests=config.interests.interests,
            preferred_categories=config.interests.preferred_categories,
            projects=config.interests.projects,
            preferred_depth=config.interests.preferred_depth,
            excluded_topics=config.interests.excluded_topics,
            timezone=config.settings.app_timezone,
            email=config.settings.user_email,
        )
        db = create_database_client(config)
    except (ConfigurationError, ValueError) as exc:
        logger.error("Invalid profile or database configuration: %s", exc)
        return 1

    try:
        async with db:
            if migrate:
                await apply_migrations(db)
            repo = UserProfileRepository(db)
            saved = await repo.upsert_profile(profile)
            logger.info(
                "Upserted user profile id=%s (interests=%d, projects=%d, timezone=%s)",
                saved.id,
                len(saved.interests),
                len(saved.projects),
                saved.timezone,
            )
    except (DatabaseError, MigrationError) as exc:
        logger.error("Failed to seed user profile: %s", exc)
        return 1

    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed initial user_profile in PostgreSQL")
    parser.add_argument(
        "--skip-migrate",
        action="store_true",
        help="Skip running pending SQL migrations before seeding.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return asyncio.run(seed_profile(migrate=not args.skip_migrate))


if __name__ == "__main__":
    sys.exit(main())
