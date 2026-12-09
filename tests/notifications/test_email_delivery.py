"""Unit tests for Jinja2 email templates, ResendEmailNotifier, and delivery state machine."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

import pytest
from resend import exceptions as resend_exceptions

from app.database import BriefingRepository, DatabaseClient
from app.models import (
    BriefingItemEntry,
    BriefingSection,
    DailyBriefingContent,
    DeliveryStatus,
    RecommendationAction,
)
from app.notifications import (
    EmailDeliveryError,
    ResendEmailNotifier,
    build_idempotency_key,
    deliver_briefing,
    render_daily_email,
)
from tests.test_database import FakeConnection, FakePool


def _sample_content(*, xss_payload: bool = False, fallback: bool = False) -> DailyBriefingContent:
    title = "<script>alert(1)</script>Acme MCP" if xss_payload else "Acme MCP"
    url = "javascript:alert(1)" if xss_payload else "https://github.com/acme/mcp"
    return DailyBriefingContent(
        subject="AgentStorm Daily Intelligence — 2026-12-09",
        executive_summary="Focused update on MCP and inference infrastructure.",
        sections=[
            BriefingSection(
                title="Frameworks and Developer Tools",
                items=[
                    BriefingItemEntry(
                        canonical_key="github:acme/mcp",
                        title=title,
                        what_happened="Released v1.0 with async transport.",
                        why_it_matters="Reduces latency in multi-agent tool calls.",
                        should_explore="Experiment inside Watchout AI.",
                        recommendation=RecommendationAction.EXPERIMENT,
                        related_projects=["Watchout AI"],
                        source_url=url,
                        development_type="new_release",
                        verified_facts=["Supports Python 3.12+"],
                    )
                ],
            )
        ],
        worth_exploring_today=["Test Acme MCP in Watchout AI"],
        fallback_used=fallback,
    )


def test_render_daily_email_html_text_and_xss_protection() -> None:
    content = _sample_content(xss_payload=True, fallback=True)
    subject, html_body, text_body = render_daily_email(
        content,
        briefing_date=date(2026, 12, 9),
        timezone_name="Asia/Kolkata",
        generated_at=datetime(2026, 12, 9, 2, 30, tzinfo=UTC),
    )

    assert "AgentStorm Daily Intelligence" in subject
    assert "<script>" not in html_body
    assert "&lt;script&gt;" in html_body
    assert "javascript:alert" not in html_body
    assert "Factual Fallback Mode" in html_body

    assert "EXECUTIVE SUMMARY" in text_body
    assert "Acme MCP" in text_body
    assert "WHAT IS WORTH EXPLORING TODAY" in text_body


async def test_resend_notifier_retries_transient_429_and_scrubs_api_key() -> None:
    calls = 0
    seen_options: list[dict[str, Any]] = []

    async def fake_send(params: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        seen_options.append(options)
        if calls == 1:
            raise resend_exceptions.RateLimitError(
                429,
                "rate_limit_exceeded",
                "Too many requests",
                "Retry later",
            )
        return {"id": "re_msg_12345"}

    async def fake_sleep(_: float) -> None:
        return None

    notifier = ResendEmailNotifier(
        api_key="re_secret_test_key",
        from_email="AgentStorm <onboarding@resend.dev>",
        max_retries=2,
        send_fn=fake_send,
        sleep_fn=fake_sleep,
    )
    res = await notifier.send_email(
        to_email="dev@example.com",
        subject="Test",
        html_body="<p>Hi</p>",
        text_body="Hi",
        idempotency_key="agentstorm:user:2026-12-09",
    )

    assert calls == 2
    assert res.provider_message_id == "re_msg_12345"
    assert res.attempts == 2
    assert seen_options[0]["idempotency_key"] == "agentstorm:user:2026-12-09"

    # Non-retryable 403 error scrubs api key and fails fast
    async def fail_403(params: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
        raise resend_exceptions.ResendError(
            403,
            "validation_error",
            "Domain unverified using re_secret_test_key",
            "Verify domain",
        )

    bad_notifier = ResendEmailNotifier(
        api_key="re_secret_test_key",
        from_email="AgentStorm <onboarding@resend.dev>",
        max_retries=2,
        send_fn=fail_403,
        sleep_fn=fake_sleep,
    )
    with pytest.raises(EmailDeliveryError) as exc_info:
        await bad_notifier.send_email(
            to_email="other@example.com",
            subject="Test",
            html_body="<p>Hi</p>",
            text_body="Hi",
            idempotency_key="k1",
        )
    assert "re_secret_test_key" not in str(exc_info.value)


def _briefing_row(
    *,
    briefing_id: Any,
    user_id: Any,
    status: str,
    provider_message_id: str | None = None,
    error_message: str | None = None,
) -> dict[str, Any]:
    now = datetime(2026, 12, 9, 2, 30, tzinfo=UTC)
    return {
        "id": briefing_id,
        "user_id": user_id,
        "briefing_date": date(2026, 12, 9),
        "idempotency_key": build_idempotency_key(user_id, date(2026, 12, 9)),
        "content_html": "<p>HTML</p>",
        "content_text": "TEXT",
        "selected_item_ids": "[]",
        "status": status,
        "provider_message_id": provider_message_id,
        "error_message": error_message,
        "sent_at": now if status == "SENT" else None,
        "execution_id": "exec-1",
        "created_at": now,
        "updated_at": now,
    }


async def test_deliver_briefing_prevents_duplicate_daily_emails() -> None:
    conn = FakeConnection()
    db = DatabaseClient("postgresql://postgres:secret@localhost:5432/agentstorm")
    db._pool = FakePool(conn)  # type: ignore[assignment]
    repo = BriefingRepository(db)

    briefing_id = uuid4()
    user_id = uuid4()

    # Protected SENT row returns None on ON CONFLICT UPDATE, then get_by_date returns SENT
    conn.fetchrow_responses.extend(
        [
            None,
            _briefing_row(
                briefing_id=briefing_id,
                user_id=user_id,
                status="SENT",
                provider_message_id="re_already_sent",
            ),
        ]
    )

    send_called = False

    async def fake_send(params: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
        nonlocal send_called
        send_called = True
        return {"id": "should_not_run"}

    notifier = ResendEmailNotifier(
        api_key="re_test_key",
        from_email="AgentStorm <onboarding@resend.dev>",
        send_fn=fake_send,
    )
    outcome = await deliver_briefing(
        db,
        repo,
        notifier,
        briefing_date=date(2026, 12, 9),
        user_id=user_id,
        recipient_email="dev@example.com",
        content=_sample_content(),
        selected_item_ids=[],
        execution_id="exec-1",
    )

    assert send_called is False
    assert outcome.sent is False
    assert outcome.skipped_duplicate is True
    assert outcome.provider_message_id == "re_already_sent"


async def test_deliver_briefing_transitions_generated_sending_sent_and_failed() -> None:
    conn = FakeConnection()
    db = DatabaseClient("postgresql://postgres:secret@localhost:5432/agentstorm")
    db._pool = FakePool(conn)  # type: ignore[assignment]
    repo = BriefingRepository(db)

    briefing_id = uuid4()
    user_id = uuid4()

    # Happy path: save(GENERATED) -> claim(SENDING) -> next_attempt(1) -> mark_sent(SENT)
    conn.fetchrow_responses.extend(
        [
            _briefing_row(briefing_id=briefing_id, user_id=user_id, status="GENERATED"),
            _briefing_row(briefing_id=briefing_id, user_id=user_id, status="SENDING"),
            _briefing_row(
                briefing_id=briefing_id,
                user_id=user_id,
                status="SENT",
                provider_message_id="re_ok_999",
            ),
        ]
    )
    conn.fetchval_responses.append(1)

    async def ok_send(params: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
        return {"id": "re_ok_999"}

    notifier = ResendEmailNotifier(
        api_key="re_test_key",
        from_email="AgentStorm <onboarding@resend.dev>",
        send_fn=ok_send,
    )
    outcome = await deliver_briefing(
        db,
        repo,
        notifier,
        briefing_date=date(2026, 12, 9),
        user_id=user_id,
        recipient_email="dev@example.com",
        content=_sample_content(),
        selected_item_ids=[],
        execution_id="exec-1",
    )

    assert outcome.sent is True
    assert outcome.briefing.status == DeliveryStatus.SENT
    assert outcome.provider_message_id == "re_ok_999"
    assert any("INSERT INTO delivery_attempts" in q for q, _ in conn.executed)

    # Failure path: save(GENERATED) -> claim(SENDING) -> next_attempt(1) -> mark_failed(FAILED)
    conn.executed.clear()
    conn.fetchrow_responses.extend(
        [
            _briefing_row(briefing_id=briefing_id, user_id=user_id, status="GENERATED"),
            _briefing_row(briefing_id=briefing_id, user_id=user_id, status="SENDING"),
            _briefing_row(
                briefing_id=briefing_id,
                user_id=user_id,
                status="FAILED",
                error_message="403 Forbidden",
            ),
        ]
    )
    conn.fetchval_responses.append(1)

    async def fail_send(params: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
        raise resend_exceptions.ResendError(403, "forbidden", "Forbidden", "Fix domain")

    failing_notifier = ResendEmailNotifier(
        api_key="re_test_key",
        from_email="AgentStorm <onboarding@resend.dev>",
        send_fn=fail_send,
    )
    fail_outcome = await deliver_briefing(
        db,
        repo,
        failing_notifier,
        briefing_date=date(2026, 12, 9),
        user_id=user_id,
        recipient_email="dev@example.com",
        content=_sample_content(),
        selected_item_ids=[],
        execution_id="exec-2",
    )

    assert fail_outcome.sent is False
    assert fail_outcome.skipped_duplicate is False
    assert fail_outcome.briefing.status == DeliveryStatus.FAILED
    assert any("INSERT INTO delivery_attempts" in q for q, _ in conn.executed)
