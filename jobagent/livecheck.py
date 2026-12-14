"""Is the posting still up? Re-open its page before telling Jez about it.

A posting counts as gone when the page returns 404/410, or redirects to a
search or listing page (Himalayas does this for removed jobs).
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse

from jobagent.sources.http import head_or_get

log = logging.getLogger(__name__)

_GONE_MARKERS = (
    "this job is no longer available", "job not found", "no longer accepting applications",
    "position has been filled", "this position is closed", "job has expired", "posting has closed",
)


def is_live(url: str) -> bool | None:
    """True = live, False = gone, None = could not tell (network problem)."""
    if not url:
        return None
    try:
        response = head_or_get(url)
    except Exception as error:  # noqa: BLE001
        log.info("live check failed for %s: %s", url, error)
        return None

    if response.status_code in (404, 410):
        return False
    if response.status_code >= 400:
        return None                  # blocked or server error: don't drop the job on a guess

    original, final = urlparse(url), urlparse(str(response.url))
    if final.path.rstrip("/") != original.path.rstrip("/"):
        moved_to = final.path.lower()
        if any(part in moved_to for part in ("/search", "/jobs/api", "/jobs?")) or moved_to in ("", "/", "/jobs"):
            return False

    page = response.text[:200_000].lower()
    if any(marker in page for marker in _GONE_MARKERS):
        return False
    return True
