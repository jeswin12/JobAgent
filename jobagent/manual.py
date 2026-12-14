"""/check: score a job Jez found himself (Wellfound, HiringCafe, YC, LinkedIn alerts...).

Send a link or paste the job text. Same hard rules and same AI scoring as the
automatic scan. Many job sites build their pages with JavaScript or block bots;
when the page can't be read, Jez pastes the job text instead.
"""

from __future__ import annotations

import hashlib
import json
import re

from jobagent.config import Settings
from jobagent.db import Database
from jobagent.employer import verify_job
from jobagent.filters import apply_filters
from jobagent.models import Job
from jobagent.providers import AIRouter
from jobagent.scoring import score_jobs
from jobagent.sources.http import get_text
from jobagent.text import html_to_text

MIN_TEXT = 400              # less than this = we probably got a login wall or an empty JS shell


class CannotRead(Exception):
    pass


def job_from_input(text: str) -> Job:
    text = text.strip()
    if re.match(r"https?://\S+$", text):
        return _job_from_url(text)
    if len(text) < MIN_TEXT:
        raise CannotRead("That's too short to judge. Send the link, or paste the whole job description.")
    first_line = text.splitlines()[0][:120]
    return Job(source="manual", source_id=_hash(text), company="", title=first_line,
               url="", description=text[:12000])


def _job_from_url(url: str) -> Job:
    try:
        page = get_text(url, retries=1)
    except Exception as error:  # noqa: BLE001
        raise CannotRead(f"Couldn't open that page ({error}). Paste the job text instead.") from error
    title_match = re.search(r"<title[^>]*>(.*?)</title>", page, re.IGNORECASE | re.DOTALL)
    title = html_to_text(title_match.group(1)) if title_match else url
    body = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", page)
    text = html_to_text(body)
    if len(text) < MIN_TEXT:
        raise CannotRead("That site doesn't let programs read the page (login or JavaScript). "
                         "Paste the job text instead: /check followed by the text.")
    return Job(source="manual", source_id=_hash(url), company="", title=title[:150], url=url,
               apply_url=url, description=text[:12000])


def check(text: str, settings: Settings, db: Database, router: AIRouter):
    """Filter and score one job. Returns (db_row, filter_result)."""
    job = job_from_input(text)
    result = apply_filters(job, settings.criteria)
    # You found it yourself, so a missing date or location is a question, not a reason to hide it.
    db.insert_job(job, result)
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job.id,)).fetchone()
    if result.status != "reject" and job.url:
        db.save_verdict(job.id, verify_job(job, settings.criteria.get("freshness", {}).get("max_age_days", 7)))
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job.id,)).fetchone()
        if row["filter_status"] == "reject":            # the employer's page broke a rule
            result.status, result.reasons = "reject", json.loads(row["filter_reasons"] or "[]")
    if row["score"] is None and row["filter_status"] != "reject":
        score_jobs([row], router, settings.experience, settings.criteria)
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job.id,)).fetchone()
    return row, result


def _hash(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:16]
