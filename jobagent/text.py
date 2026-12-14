"""Small helpers for cleaning text and reading dates from job sources."""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

_TAG = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")


def html_to_text(value: str | None) -> str:
    """Turn an HTML description into plain text. Handles double-escaped HTML (Greenhouse)."""
    if not value:
        return ""
    text = html.unescape(html.unescape(value))
    text = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>", "\n", text)
    text = _TAG.sub(" ", text)
    text = _SPACES.sub(" ", text)
    text = _BLANK_LINES.sub("\n", text)
    return text.strip()


def parse_date(value) -> datetime | None:
    """Read a posting date in any of the shapes sources use. Returns UTC, or None if unknown."""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().isdigit()):
            number = float(value)
            if number > 1e12:          # milliseconds since 1970
                number /= 1000
            return datetime.fromtimestamp(number, tz=timezone.utc)
        text = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def parse_rss_date(value: str | None) -> datetime | None:
    """RSS dates look like 'Mon, 07 Dec 2026 10:20:06 +0000'."""
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError, IndexError):
        return parse_date(value)
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def contains_phrase(text: str, phrase: str) -> bool:
    """True if phrase appears in text as whole words (case-insensitive)."""
    return re.search(rf"(?<![a-z0-9]){re.escape(str(phrase).lower())}(?![a-z0-9])", text.lower()) is not None


def find_phrase(text: str, phrase: str) -> int:
    """Position of phrase as whole words, or -1."""
    match = re.search(rf"(?<![a-z0-9]){re.escape(str(phrase).lower())}(?![a-z0-9])", text.lower())
    return match.start() if match else -1


def shorten(text: str, limit: int) -> str:
    """Cut text to at most limit characters, at a word boundary."""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0]
    return cut + "…"
