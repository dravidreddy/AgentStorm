"""Logging setup with UTC timestamps and credential redaction."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterable
from urllib.parse import urlsplit, urlunsplit

_URI_CREDENTIAL_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:\s/@]+:)([^@\s/]+)(@)")


def redact_database_url(url: str) -> str:
    """Return a database connection URL with its password replaced by '***'."""
    if not url:
        return url
    try:
        parsed = urlsplit(url)
    except ValueError:
        return _URI_CREDENTIAL_RE.sub(r"\1***\3", url)

    if parsed.password is None:
        return url

    username = parsed.username or ""
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = f":{parsed.port}" if parsed.port is not None else ""
    netloc = f"{username}:***@{host}{port}"
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


def scrub_secrets(text: str, secrets: Iterable[str]) -> str:
    """Remove known secret values and URI passwords from a log string."""
    scrubbed = _URI_CREDENTIAL_RE.sub(r"\1***\3", text)
    for secret in secrets:
        if secret and len(secret) >= 4:
            scrubbed = scrubbed.replace(secret, "***")
    return scrubbed


class RedactingUTCFormatter(logging.Formatter):
    """Formatter that renders timestamps in UTC and scrubs sensitive values."""

    converter = time.gmtime

    def __init__(self, fmt: str, datefmt: str | None = None, secrets: Iterable[str] = ()) -> None:
        super().__init__(fmt=fmt, datefmt=datefmt)
        self._secrets = tuple(s for s in secrets if s)

    def format(self, record: logging.LogRecord) -> str:
        rendered = super().format(record)
        return scrub_secrets(rendered, self._secrets)


def configure_logging(level: str = "INFO", secrets: Iterable[str] = ()) -> logging.Logger:
    """Configure root logging for AgentStorm with UTC timestamps and redaction."""
    numeric_level = getattr(logging, level.upper(), None)
    if not isinstance(numeric_level, int):
        numeric_level = logging.INFO

    formatter = RedactingUTCFormatter(
        fmt="%(asctime)sZ | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
        secrets=secrets,
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)

    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(numeric_level)
    stream_handler.setFormatter(formatter)
    root_logger.addHandler(stream_handler)

    return logging.getLogger("agentstorm")
