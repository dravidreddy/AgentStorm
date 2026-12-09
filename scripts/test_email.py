"""Send a verification email through Resend using Jinja2 templates."""

from __future__ import annotations

import asyncio
import logging
import sys
from uuid import uuid4

from app.config import ConfigurationError, load_app_config
from app.main import create_email_notifier
from app.models import (
    BriefingItemEntry,
    BriefingSection,
    DailyBriefingContent,
    RecommendationAction,
)
from app.models.technology import utc_now
from app.notifications import EmailDeliveryError, render_daily_email
from app.utils.logging import configure_logging

logger = logging.getLogger("agentstorm.test_email")


async def send_test_email() -> int:
    """Render a sample briefing and send it to USER_EMAIL via Resend."""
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
        logger.error("USER_EMAIL must be configured in .env to run test_email.")
        return 1

    try:
        notifier = create_email_notifier(config)
    except ConfigurationError as exc:
        logger.error("Email configuration error: %s", exc)
        return 1

    now = utc_now()
    briefing_date = now.date()
    sample = DailyBriefingContent(
        subject=f"AgentStorm Test Briefing — {briefing_date.isoformat()}",
        executive_summary=(
            "This is a verification email confirming Resend delivery, HTML/plain-text "
            "Jinja2 rendering, and sender configuration for AgentStorm."
        ),
        sections=[
            BriefingSection(
                title="Verification Check",
                items=[
                    BriefingItemEntry(
                        canonical_key="test:agentstorm-email",
                        title="AgentStorm Delivery Verification",
                        what_happened=(
                            "Rendered both desktop/mobile HTML and plain-text templates."
                        ),
                        why_it_matters=(
                            "Confirms Resend API authentication and verified sender delivery."
                        ),
                        should_explore="No action needed — email pipeline is operational.",
                        recommendation=RecommendationAction.ADOPT,
                        related_projects=[p.name for p in config.interests.projects[:2]],
                        source_url="https://github.com",
                        development_type="new_release",
                        verified_facts=[
                            f"Timezone: {config.settings.app_timezone}",
                            f"LLM Model: {config.settings.llm_model}",
                        ],
                    )
                ],
            )
        ],
        worth_exploring_today=["Proceed to run AgentStorm end-to-end daily briefing."],
        fallback_used=False,
    )

    subject, html_body, text_body = render_daily_email(
        sample,
        briefing_date=briefing_date,
        timezone_name=config.settings.app_timezone,
        generated_at=now,
    )
    try:
        res = await notifier.send_email(
            to_email=config.settings.user_email,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            idempotency_key=f"agentstorm-test:{uuid4().hex}",
        )
    except EmailDeliveryError as exc:
        logger.error("Test email failed: %s", exc)
        return 1

    logger.info(
        "Test email sent successfully (provider_message_id=%s, attempts=%d)",
        res.provider_message_id,
        res.attempts,
    )
    return 0


def main() -> int:
    return asyncio.run(send_test_email())


if __name__ == "__main__":
    sys.exit(main())
