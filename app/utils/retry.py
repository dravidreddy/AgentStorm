"""Bounded async HTTP retry utilities built on tenacity and httpx."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Collection
from typing import Any

import httpx
from tenacity import AsyncRetrying, RetryCallState, retry_if_exception, stop_after_attempt

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class RetryableHTTPError(RuntimeError):
    """Transient HTTP error eligible for bounded retry."""

    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds


class NonRetryableHTTPError(RuntimeError):
    """HTTP error that should fail immediately without retrying."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def _parse_retry_after(header_value: str | None) -> float | None:
    """Parse numeric Retry-After header seconds when present."""
    if not header_value:
        return None
    try:
        seconds = float(header_value.strip())
    except ValueError:
        return None
    return max(0.0, seconds)


def _is_retryable_exception(exc: BaseException) -> bool:
    return isinstance(exc, (RetryableHTTPError, httpx.TimeoutException, httpx.TransportError))


def _wait_with_retry_after(
    *,
    base_delay: float,
    max_delay: float,
) -> Callable[[RetryCallState], float]:
    def _wait(retry_state: RetryCallState) -> float:
        outcome = retry_state.outcome
        if outcome is not None:
            exc = outcome.exception()
            if isinstance(exc, RetryableHTTPError) and exc.retry_after_seconds is not None:
                return min(exc.retry_after_seconds, max_delay)
        exponent = max(0, retry_state.attempt_number - 1)
        return min(base_delay * (2**exponent), max_delay)

    return _wait


async def request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 15.0,
    allowed_statuses: Collection[int] = (200,),
    sleep_fn: Callable[[float], Awaitable[None]] | None = None,
) -> httpx.Response:
    """Execute an HTTP request with bounded exponential backoff and Retry-After support."""
    retrying_kwargs: dict[str, Any] = {
        "stop": stop_after_attempt(max_attempts),
        "retry": retry_if_exception(_is_retryable_exception),
        "wait": _wait_with_retry_after(base_delay=base_delay, max_delay=max_delay),
        "reraise": True,
    }
    if sleep_fn is not None:
        retrying_kwargs["sleep"] = sleep_fn

    async for attempt in AsyncRetrying(**retrying_kwargs):
        with attempt:
            response = await client.request(method, url, params=params, headers=headers)
            if response.status_code in allowed_statuses:
                return response

            retry_after = _parse_retry_after(response.headers.get("Retry-After"))
            if response.status_code in RETRYABLE_STATUS_CODES:
                if retry_after is not None and retry_after > max_delay:
                    raise NonRetryableHTTPError(
                        response.status_code,
                        f"HTTP {response.status_code} rate limit from {url} "
                        f"requires waiting {retry_after:.0f}s (> max_delay {max_delay:.0f}s)",
                    )
                logger.warning(
                    "Transient HTTP %s for %s (attempt %d/%d)",
                    response.status_code,
                    url,
                    attempt.retry_state.attempt_number,
                    max_attempts,
                )
                raise RetryableHTTPError(
                    response.status_code,
                    f"Transient HTTP {response.status_code} from {url}",
                    retry_after_seconds=retry_after,
                )

            # GitHub secondary rate limits sometimes surface as 403 with Retry-After or remaining=0
            if response.status_code == 403 and response.headers.get("X-RateLimit-Remaining") == "0":
                raise NonRetryableHTTPError(
                    403,
                    f"Rate limit exhausted (HTTP 403) for {url}",
                )

            raise NonRetryableHTTPError(
                response.status_code,
                f"HTTP {response.status_code} from {url}",
            )

    raise RuntimeError(f"Exhausted retry loop unexpectedly for {url}")  # pragma: no cover
