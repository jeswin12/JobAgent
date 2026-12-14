"""Fetch jobs from every source. One broken source never stops the others."""

from __future__ import annotations

import logging
import time

from jobagent.models import Job
from jobagent.sources import ats, boards, feeds

log = logging.getLogger(__name__)

# RemoteOK was removed on 8 Dec 2026: almost all its jobs are engineering roles your rules reject.
BOARD_FETCHERS = {
    "himalayas": boards.fetch_himalayas,
    "remotive": boards.fetch_remotive,
    "workingnomads": boards.fetch_workingnomads,
    "weworkremotely": feeds.fetch_wwr,
    "jobicy": feeds.fetch_jobicy,
    "realworkfromanywhere": feeds.fetch_rwfa,
    "jobgether": feeds.fetch_jobgether,
    "remotejobs": feeds.fetch_remotejobs,          # added 14 Dec 2026: remote jobs open to India
}


def fetch_all(targets: list[dict]) -> tuple[list[Job], dict[str, str]]:
    """Return (jobs, errors). errors maps source name -> short error message."""
    jobs: list[Job] = []
    errors: dict[str, str] = {}

    for name, fetch in BOARD_FETCHERS.items():
        try:
            found = fetch()
            jobs.extend(found)
            log.info("%s: %d jobs", name, len(found))
        except Exception as error:  # noqa: BLE001 - keep going whatever breaks
            errors[name] = str(error)[:200]
            log.warning("%s failed: %s", name, error)

    for target in targets:
        name, ats_type, slug = target.get("name", ""), target.get("ats", ""), target.get("slug", "")
        fetch = ats.FETCHERS.get(ats_type)
        if not fetch or not slug:
            errors[f"{ats_type}:{slug}"] = "unknown ATS type or missing slug in targets.yaml"
            continue
        try:
            found = fetch(name, slug)
            jobs.extend(found)
            log.info("%s (%s): %d jobs", name, ats_type, len(found))
        except Exception as error:  # noqa: BLE001
            errors[f"{ats_type}:{slug}"] = str(error)[:200]
            log.warning("%s (%s) failed: %s", name, ats_type, error)
        time.sleep(1)                # be gentle with company boards

    return dedupe(jobs), errors


def dedupe(jobs: list[Job]) -> list[Job]:
    """The same job often appears on several boards. Keep the first one seen.

    Company boards come last in fetch_all, so we prefer them by walking the list backwards.
    """
    seen: set[tuple[str, str]] = set()
    kept: list[Job] = []
    for job in reversed(jobs):
        key = (_norm(job.company), _norm(job.title))
        if key in seen:
            continue
        seen.add(key)
        kept.append(job)
    kept.reverse()
    return kept


def _norm(value: str) -> str:
    return " ".join("".join(c for c in value.lower() if c.isalnum() or c == " ").split())
