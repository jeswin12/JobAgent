"""Public remote-job boards: Himalayas, Remotive, RemoteOK, Working Nomads.

Each parse_* function turns the source's raw JSON into Job objects, so it can be
tested with saved sample responses. Each fetch_* function calls the live API.

Terms we follow (checked December 2026):
- Himalayas: apply through `applicationLink`; credit Himalayas with a link back.
- Remotive: fetch at most about 4 times a day; link back and credit Remotive.
- RemoteOK: link back to the RemoteOK job URL and credit RemoteOK.
- All: personal use only; we never republish jobs anywhere.
"""

from __future__ import annotations

import re

from jobagent.models import Job
from jobagent.sources.http import get_json
from jobagent.text import html_to_text, parse_date

# ---------- Himalayas ----------
HIMALAYAS_URL = "https://himalayas.app/jobs/api"


def parse_himalayas(data: dict) -> list[Job]:
    jobs = []
    for raw in data.get("jobs", []) or []:
        restrictions = raw.get("locationRestrictions") or []
        location = ", ".join(_as_text(r) for r in restrictions) if restrictions else "Worldwide"
        jobs.append(Job(
            source="himalayas",
            source_id=str(raw.get("guid") or raw.get("applicationLink") or raw.get("title")),
            company=raw.get("companyName", "") or "",
            title=raw.get("title", "") or "",
            url=raw.get("applicationLink", "") or "",
            apply_url=raw.get("applicationLink", "") or "",
            location_text=location,
            posted_at=parse_date(raw.get("pubDate")),
            salary_min=_num(raw.get("minSalary")),
            salary_max=_num(raw.get("maxSalary")),
            salary_currency=(raw.get("currency") or "").upper(),
            salary_period=_period(raw.get("salaryPeriod") or "year"),
            employment_type=raw.get("employmentType", "") or "",
            description=html_to_text(raw.get("description") or raw.get("excerpt")),
            is_remote=True,
        ))
    return jobs


def fetch_himalayas(pages: int = 5) -> list[Job]:
    """Newest jobs, 20 per page (the API maximum)."""
    jobs: list[Job] = []
    cursor = None
    for _ in range(pages):
        params = {"limit": 20}
        if cursor:
            params["cursor"] = cursor
        data = get_json(HIMALAYAS_URL, params=params)
        jobs.extend(parse_himalayas(data))
        cursor = data.get("nextCursor")
        if not cursor:
            break
    return jobs


# ---------- Remotive ----------
REMOTIVE_URL = "https://remotive.com/api/remote-jobs"


def parse_remotive(data: dict) -> list[Job]:
    jobs = []
    for raw in data.get("jobs", []) or []:
        jobs.append(Job(
            source="remotive",
            source_id=str(raw.get("id")),
            company=raw.get("company_name", "") or "",
            title=raw.get("title", "") or "",
            url=raw.get("url", "") or "",
            apply_url=raw.get("url", "") or "",
            location_text=raw.get("candidate_required_location", "") or "",
            posted_at=parse_date(raw.get("publication_date")),
            salary_text=raw.get("salary", "") or "",
            employment_type=raw.get("job_type", "") or "",
            description=html_to_text(raw.get("description")),
            is_remote=True,
        ))
    return jobs


def fetch_remotive() -> list[Job]:
    return parse_remotive(get_json(REMOTIVE_URL))


# ---------- RemoteOK ----------
REMOTEOK_URL = "https://remoteok.com/api"


def parse_remoteok(data: list) -> list[Job]:
    jobs = []
    for raw in data or []:
        if not isinstance(raw, dict) or "position" not in raw:
            continue                     # the first item is a legal notice, not a job
        jobs.append(Job(
            source="remoteok",
            source_id=str(raw.get("id") or raw.get("slug")),
            company=raw.get("company", "") or "",
            title=raw.get("position", "") or "",
            url=raw.get("url", "") or "",
            apply_url=raw.get("apply_url", "") or raw.get("url", "") or "",
            location_text=raw.get("location", "") or "",
            posted_at=parse_date(raw.get("epoch") or raw.get("date")),
            salary_min=_num(raw.get("salary_min")),
            salary_max=_num(raw.get("salary_max")),
            salary_currency="USD" if _num(raw.get("salary_max")) else "",
            salary_period="year" if _num(raw.get("salary_max")) else "",
            description=html_to_text(raw.get("description")),
            is_remote=True,
        ))
    return jobs


def fetch_remoteok() -> list[Job]:
    return parse_remoteok(get_json(REMOTEOK_URL))


# ---------- Working Nomads ----------
WORKINGNOMADS_URL = "https://www.workingnomads.com/api/exposed_jobs/"


def parse_workingnomads(data: list) -> list[Job]:
    jobs = []
    for raw in data or []:
        url = raw.get("url", "") or ""
        match = re.search(r"/(\d+)/?$", url)
        jobs.append(Job(
            source="workingnomads",
            source_id=match.group(1) if match else url,
            company=raw.get("company_name", "") or "",
            title=raw.get("title", "") or "",
            url=url,
            apply_url=url,
            location_text=raw.get("location", "") or "",
            posted_at=parse_date(raw.get("pub_date")),
            description=html_to_text(raw.get("description")),
            is_remote=True,
        ))
    return jobs


def fetch_workingnomads() -> list[Job]:
    return parse_workingnomads(get_json(WORKINGNOMADS_URL))


# ---------- helpers ----------
def _num(value) -> float | None:
    try:
        number = float(value)
        return number if number > 0 else None
    except (TypeError, ValueError):
        return None


def _period(value: str) -> str:
    value = (value or "").lower()
    if "hour" in value:
        return "hour"
    if "month" in value:
        return "month"
    if "week" in value:
        return "week"
    return "year"


def _as_text(value) -> str:
    if isinstance(value, dict):
        return str(value.get("name") or value.get("alpha2") or value)
    return str(value)
