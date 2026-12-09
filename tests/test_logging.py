"""Tests for UTC logging and secret redaction."""

from __future__ import annotations

import logging

from app.utils.logging import RedactingUTCFormatter, redact_database_url, scrub_secrets


def test_redact_database_url_masks_password() -> None:
    dsn = "postgresql://postgres.proj:supersecretpass@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require"
    redacted = redact_database_url(dsn)
    assert "supersecretpass" not in redacted
    assert "postgres.proj:***@" in redacted
    assert "aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require" in redacted


def test_redact_database_url_without_password_leaves_clean() -> None:
    dsn = "postgresql://postgres@localhost:5432/agentstorm"
    assert redact_database_url(dsn) == dsn


def test_formatter_scrubs_secrets_and_uses_utc_format() -> None:
    secret_key = "sk-test-secret-value-12345"
    formatter = RedactingUTCFormatter(
        fmt="%(asctime)sZ | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
        secrets=[secret_key],
    )
    record = logging.LogRecord(
        name="agentstorm.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=10,
        msg="Failed with key=%s and url=%s",
        args=(secret_key, "postgresql://user:dbpass99@db.example.com:5432/app"),
        exc_info=None,
    )
    rendered = formatter.format(record)
    assert secret_key not in rendered
    assert "dbpass99" not in rendered
    assert "***" in rendered
    assert "Z | ERROR |" in rendered


def test_scrub_secrets_ignores_short_tokens() -> None:
    assert scrub_secrets("value=abc", ["abc"]) == "value=abc"
