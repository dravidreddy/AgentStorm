"""Prompt file loader and untrusted external text sanitization helpers."""

from __future__ import annotations

import re
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent

_TAG_ESCAPE_RE = re.compile(r"</?untrusted_external_data>", re.IGNORECASE)


def load_prompt(name: str) -> str:
    """Load a version-controlled markdown prompt file by stem name."""
    filename = name if name.endswith(".md") else f"{name}.md"
    path = PROMPTS_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    return path.read_text(encoding="utf-8").strip()


def sanitize_untrusted_text(text: str | None, *, max_chars: int = 4000) -> str:
    """Strip delimiter breakout attempts and clamp untrusted external text."""
    if not text:
        return ""
    cleaned = _TAG_ESCAPE_RE.sub("[filtered-tag]", text).strip()
    if len(cleaned) > max_chars:
        return cleaned[: max_chars - 3].rstrip() + "..."
    return cleaned


def wrap_untrusted_block(label: str, text: str | None, *, max_chars: int = 4000) -> str:
    """Wrap external text in explicit untrusted_external_data delimiters."""
    safe_content = sanitize_untrusted_text(text, max_chars=max_chars)
    return (
        f"<untrusted_external_data source=\"{label}\">\n"
        f"{safe_content}\n"
        f"</untrusted_external_data>"
    )
