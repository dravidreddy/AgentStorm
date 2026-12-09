"""Abstract collector contract and shared URL/text helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit

from app.models.technology import CollectedItem


class BaseCollector(ABC):
    """Common interface implemented by all external technology collectors."""

    source_name: str

    @abstractmethod
    async def fetch(self, since: datetime) -> list[CollectedItem]:
        """Retrieve and normalize items updated or published since `since` (UTC)."""


@dataclass(frozen=True)
class CollectorResult:
    """Execution outcome of a single source collector run."""

    source_name: str
    items: list[CollectedItem] = field(default_factory=list)
    succeeded: bool = True
    error: str | None = None
    duration_ms: int = 0


def validate_http_url(url: str | None) -> str | None:
    """Validate that a URL uses http/https with a host; return None otherwise."""
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    return cleaned


def clean_text(text: str | None, *, max_length: int | None = None) -> str | None:
    """Collapse excessive whitespace in external text and optionally truncate."""
    if not text:
        return None
    collapsed = " ".join(text.split())
    if not collapsed:
        return None
    if max_length is not None and len(collapsed) > max_length:
        return collapsed[: max_length - 3].rstrip() + "..."
    return collapsed
