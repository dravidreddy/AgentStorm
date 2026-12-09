"""Jinja2 rendering, Resend email delivery, and DB-backed delivery state tracking."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import resend
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel
from resend import exceptions as resend_exceptions
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

from app.database.client import DatabaseClient
from app.database.repositories import BriefingRepository
from app.models.briefing import DailyBriefing, DailyBriefingContent, DeliveryStatus
from app.models.technology import utc_now

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


class EmailDeliveryError(RuntimeError):
    """Raised when Resend fails to deliver an email after bounded retries."""


class _TransientEmailError(RuntimeError):
    """Internal wrapper for transient Resend/network errors eligible for retry."""


def _is_retryable(exc: BaseException) -> bool:
    return isinstance(
        exc,
        (_TransientEmailError, httpx.TimeoutException, httpx.TransportError, TimeoutError),
    )


class EmailSendResult(BaseModel):
    """Metadata returned after a successful Resend API send."""

    provider_message_id: str
    recipient: str
    subject: str
    idempotency_key: str
    attempts: int


@dataclass(frozen=True)
class DeliveryOutcome:
    """End-to-end persistence and delivery outcome for a daily briefing."""

    briefing: DailyBriefing
    sent: bool
    skipped_duplicate: bool = False
    provider_message_id: str | None = None
    error_message: str | None = None


def _sanitize_href(url: str) -> str:
    cleaned = (url or "").strip()
    if cleaned.startswith(("http://", "https://")):
        return cleaned
    return "#"


def render_daily_email(
    content: DailyBriefingContent,
    *,
    briefing_date: date,
    timezone_name: str = "Asia/Kolkata",
    generated_at: datetime | None = None,
) -> tuple[str, str, str]:
    """Render (subject, html_body, text_body) using Jinja2 templates with autoescape."""
    sanitized_sections = []
    for section in content.sections:
        safe_items = [
            entry.model_copy(update={"source_url": _sanitize_href(entry.source_url)})
            for entry in section.items
        ]
        if safe_items:
            sanitized_sections.append(section.model_copy(update={"items": safe_items}))

    safe_content = content.model_copy(update={"sections": sanitized_sections})
    subject = safe_content.subject.strip() or f"AgentStorm Daily Intelligence — {briefing_date}"
    ts_utc = (generated_at or utc_now()).strftime("%Y-%m-%d %H:%M UTC")

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    context = {
        "content": safe_content,
        "briefing_date": briefing_date.isoformat(),
        "timezone_name": timezone_name,
        "generated_at_utc": ts_utc,
    }

    html_body = env.get_template("daily.html").render(**context)
    text_body = env.get_template("daily.txt").render(**context)
    return subject, html_body, text_body


class ResendEmailNotifier:
    """Async email sender backed by the official Resend Python SDK."""

    def __init__(
        self,
        *,
        api_key: str,
        from_email: str,
        max_retries: int = 2,
        send_fn: Callable[[dict[str, Any], dict[str, Any]], Awaitable[Any]] | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        if send_fn is None and (not api_key or not api_key.strip()):
            raise ValueError("ResendEmailNotifier requires a non-empty api_key.")
        if not from_email or not from_email.strip():
            raise ValueError("ResendEmailNotifier requires a non-empty from_email.")

        self._api_key = api_key.strip()
        self._from_email = from_email.strip()
        self._max_retries = max(0, max_retries)
        self._send_fn = send_fn
        self._sleep_fn = sleep_fn

    def _scrub(self, message: str) -> str:
        if self._api_key:
            return message.replace(self._api_key, "***")
        return message

    async def send_email(
        self,
        *,
        to_email: str,
        subject: str,
        html_body: str,
        text_body: str,
        idempotency_key: str,
    ) -> EmailSendResult:
        """Send an email through Resend with bounded retries and idempotency key."""
        params: dict[str, Any] = {
            "from": self._from_email,
            "to": [to_email.strip()],
            "subject": subject,
            "html": html_body,
            "text": text_body,
        }
        options: dict[str, Any] = {"idempotency_key": idempotency_key}

        retrying_kwargs: dict[str, Any] = {
            "stop": stop_after_attempt(self._max_retries + 1),
            "retry": retry_if_exception(_is_retryable),
            "wait": wait_exponential(multiplier=1, min=1, max=10),
            "reraise": True,
        }
        if self._sleep_fn is not None:
            retrying_kwargs["sleep"] = self._sleep_fn

        attempts_used = 0
        try:
            async for attempt in AsyncRetrying(**retrying_kwargs):
                with attempt:
                    attempts_used = attempt.retry_state.attempt_number
                    try:
                        if self._send_fn is not None:
                            response = await self._send_fn(params, options)
                        else:
                            resend.api_key = self._api_key
                            response = await resend.Emails.send_async(params, options)  # type: ignore[arg-type]
                    except resend_exceptions.ResendError as exc:
                        raw_code = getattr(exc, "code", None)
                        try:
                            status_code = int(raw_code) if raw_code is not None else 0
                        except (TypeError, ValueError):
                            status_code = 0
                        msg = self._scrub(f"{type(exc).__name__} ({raw_code}): {exc}")
                        if isinstance(exc, resend_exceptions.RateLimitError) or status_code in {
                            429,
                            500,
                            502,
                            503,
                            504,
                        }:
                            logger.warning(
                                "Transient Resend error on attempt %d: %s",
                                attempts_used,
                                msg,
                            )
                            raise _TransientEmailError(msg) from exc
                        raise EmailDeliveryError(msg) from exc
                    except (TimeoutError, httpx.TimeoutException, httpx.TransportError) as exc:
                        raise _TransientEmailError(f"Network error: {exc}") from exc

                    msg_id = (
                        response.get("id")
                        if isinstance(response, dict)
                        else getattr(response, "id", None)
                    )
                    if not msg_id or not isinstance(msg_id, str):
                        raise EmailDeliveryError("Resend response did not include a message ID.")

                    return EmailSendResult(
                        provider_message_id=msg_id,
                        recipient=to_email.strip(),
                        subject=subject,
                        idempotency_key=idempotency_key,
                        attempts=attempts_used,
                    )
        except EmailDeliveryError:
            raise
        except Exception as exc:
            raise EmailDeliveryError(self._scrub(f"{type(exc).__name__}: {exc}")) from exc

        raise EmailDeliveryError("Email delivery exited retry loop unexpectedly.")


def build_idempotency_key(user_id: UUID | None, briefing_date: date) -> str:
    """Build stable daily idempotency key for briefing persistence and Resend."""
    owner = str(user_id) if user_id is not None else "primary"
    return f"agentstorm:{owner}:{briefing_date.isoformat()}"


async def deliver_briefing(
    db: DatabaseClient,
    briefing_repo: BriefingRepository,
    notifier: ResendEmailNotifier,
    *,
    briefing_date: date,
    user_id: UUID | None,
    recipient_email: str,
    content: DailyBriefingContent,
    selected_item_ids: list[UUID],
    execution_id: str,
    timezone_name: str = "Asia/Kolkata",
    force_resend: bool = False,
) -> DeliveryOutcome:
    """Persist GENERATED briefing, enforce idempotency, send email, and record status."""
    subject, html_body, text_body = render_daily_email(
        content,
        briefing_date=briefing_date,
        timezone_name=timezone_name,
    )
    idempotency_key = build_idempotency_key(user_id, briefing_date)

    draft_record = DailyBriefing(
        user_id=user_id,
        briefing_date=briefing_date,
        idempotency_key=idempotency_key,
        content_html=html_body,
        content_text=text_body,
        selected_item_ids=selected_item_ids,
        status=DeliveryStatus.GENERATED,
        execution_id=execution_id,
    )

    saved = await briefing_repo.save_generated_briefing(
        draft_record,
        overwrite_sent=force_resend,
    )
    assert saved.id is not None

    if saved.status in {DeliveryStatus.SENT, DeliveryStatus.SENDING} and not force_resend:
        logger.info(
            "Skipping duplicate email delivery for %s (status=%s, message_id=%s)",
            briefing_date.isoformat(),
            saved.status.value,
            saved.provider_message_id,
        )
        return DeliveryOutcome(
            briefing=saved,
            sent=False,
            skipped_duplicate=True,
            provider_message_id=saved.provider_message_id,
        )

    claimed = await briefing_repo.claim_for_sending(saved.id, force=force_resend)
    if claimed is None:
        latest = await briefing_repo.get_by_date(briefing_date)
        return DeliveryOutcome(
            briefing=latest or saved,
            sent=False,
            skipped_duplicate=True,
            provider_message_id=(latest or saved).provider_message_id,
        )

    attempt_number = await briefing_repo.get_next_attempt_number(saved.id)
    send_idem_key = (
        f"{idempotency_key}:attempt-{attempt_number}" if force_resend else idempotency_key
    )

    try:
        send_res = await notifier.send_email(
            to_email=recipient_email,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            idempotency_key=send_idem_key,
        )
    except EmailDeliveryError as exc:
        err_msg = str(exc)
        async with db.transaction() as conn:
            failed = await briefing_repo.mark_failed(
                saved.id,
                error_message=err_msg,
                conn=conn,
            )
            await briefing_repo.record_delivery_attempt(
                saved.id,
                attempt_number=attempt_number,
                status=DeliveryStatus.FAILED,
                error_message=err_msg,
                conn=conn,
            )
        logger.error(
            "Email delivery failed for %s (attempt=%d): %s",
            briefing_date.isoformat(),
            attempt_number,
            err_msg,
        )
        return DeliveryOutcome(
            briefing=failed,
            sent=False,
            skipped_duplicate=False,
            error_message=err_msg,
        )

    sent_at = utc_now()
    async with db.transaction() as conn:
        sent_briefing = await briefing_repo.mark_sent(
            saved.id,
            provider_message_id=send_res.provider_message_id,
            sent_at=sent_at,
            conn=conn,
        )
        await briefing_repo.record_delivery_attempt(
            saved.id,
            attempt_number=attempt_number,
            status=DeliveryStatus.SENT,
            provider_message_id=send_res.provider_message_id,
            attempted_at=sent_at,
            conn=conn,
        )

    logger.info(
        "Briefing email sent for %s (provider_message_id=%s, attempts=%d)",
        briefing_date.isoformat(),
        send_res.provider_message_id,
        send_res.attempts,
    )
    return DeliveryOutcome(
        briefing=sent_briefing,
        sent=True,
        skipped_duplicate=False,
        provider_message_id=send_res.provider_message_id,
    )
