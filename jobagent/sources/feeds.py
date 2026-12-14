"""More remote-job sources: We Work Remotely, Jobicy, Real Work From Anywhere, Jobgether.

Terms we follow (checked December 2026):
- We Work Remotely RSS: anyone may use it; link back to We Work Remotely.
- Jobicy API: free, no key; a few passes a day; credit Jobicy and keep its job links.
- Real Work From Anywhere RSS: free, no account.
- Jobgether API: free, no key; keep volume low and cache. It has NO job description,
  so jobs from Jobgether are scored on title/company only (flagged so you open the link).
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET

from jobagent.models import Job
from jobagent.sources.http import get_json, get_text
from jobagent.text import html_to_text, parse_date, parse_rss_date

# ---------- We Work Remotely (RSS) ----------
# Only the categories that can hold your kind of role. Programming/design/devops are skipped.
WWR_FEEDS = [
    "https://weworkremotely.com/categories/remote-product-jobs.rss",
    "https://weworkremotely.com/categories/remote-management-and-finance-jobs.rss",
    "https://weworkremotely.com/categories/all-other-remote-jobs.rss",
]


def parse_wwr(xml_text: str) -> list[Job]:
    jobs = []
    for item in _items(xml_text):
        raw_title = _tag(item, "title")
        company, _, title = raw_title.partition(": ")
        if not title:                       # no "Company: " prefix
            company, title = "", raw_title
        link = _tag(item, "link") or _tag(item, "guid")
        jobs.append(Job(
            source="weworkremotely",
            source_id=_tag(item, "guid") or link,
            company=company.strip(),
            title=title.strip(),
            url=link,
            apply_url=link,
            location_text=_tag(item, "region") or _tag(item, "country"),
            posted_at=parse_rss_date(_tag(item, "pubDate")),
            employment_type=_tag(item, "type"),
            description=html_to_text(_tag(item, "description")),
            is_remote=True,
        ))
    return jobs


def fetch_wwr() -> list[Job]:
    jobs: list[Job] = []
    for url in WWR_FEEDS:
        jobs.extend(parse_wwr(get_text(url)))
    return jobs


# ---------- Real Work From Anywhere (RSS) ----------
RWFA_FEED = "https://www.realworkfromanywhere.com/rss.xml"


def parse_rwfa(xml_text: str) -> list[Job]:
    jobs = []
    for item in _items(xml_text):
        raw_title = html.unescape(_tag(item, "title"))      # this feed double-escapes: "&amp;amp;"
        company = html.unescape(_tag(item, "author"))
        title = re.sub(rf"\s+at\s+{re.escape(company)}\s*$", "", raw_title, flags=re.IGNORECASE) if company else raw_title
        link = _tag(item, "link") or _tag(item, "guid")
        jobs.append(Job(
            source="realworkfromanywhere",
            source_id=_tag(item, "guid") or link,
            company=company,
            title=title.strip(),
            url=link,
            apply_url=link,
            location_text="Anywhere",          # the whole site is work-from-anywhere only
            posted_at=parse_rss_date(_tag(item, "pubDate")),
            description=html_to_text(_tag(item, "description")),
            is_remote=True,
        ))
    return jobs


def fetch_rwfa() -> list[Job]:
    return parse_rwfa(get_text(RWFA_FEED))


# ---------- Jobicy (JSON API) ----------
JOBICY_URL = "https://jobicy.com/api/jobs"


def parse_jobicy(data: dict) -> list[Job]:
    jobs = []
    for raw in data.get("jobs", []) or []:
        jobs.append(Job(
            source="jobicy",
            source_id=str(raw.get("id")),
            company=raw.get("companyName", "") or "",
            title=html_to_text(raw.get("jobTitle", "")),
            url=raw.get("url", "") or "",
            apply_url=raw.get("url", "") or "",       # free API: apply links must stay on Jobicy
            location_text=raw.get("jobGeo", "") or "",
            posted_at=parse_date(raw.get("pubDate")),
            salary_min=_num(raw.get("salaryMin")),
            salary_max=_num(raw.get("salaryMax")),
            salary_currency=(raw.get("salaryCurrency") or "").upper(),
            salary_period=_period(raw.get("salaryPeriod")),
            employment_type=", ".join(raw.get("jobType") or []) if isinstance(raw.get("jobType"), list) else str(raw.get("jobType") or ""),
            description=html_to_text(raw.get("jobDescription") or raw.get("jobExcerpt")),
            is_remote=True,
        ))
    return jobs


def fetch_jobicy() -> list[Job]:
    return parse_jobicy(get_json(JOBICY_URL, params={"count": 100}))


# ---------- RemoteJobs.org (JSON API, no key) ----------
# Docs: remotejobs.org/developers/api. 200 requests/hour per IP. Terms: link back to RemoteJobs.org and keep the
# job's application link intact. country=IN returns jobs whose hiring location is known to include India.
REMOTEJOBS_URL = "https://remotejobs.org/api/v1/jobs"
REMOTEJOBS_PAGES = 4                        # 50 jobs per page (the API maximum)


def parse_remotejobs(data: dict) -> list[Job]:
    jobs = []
    for raw in data.get("data", []) or []:
        company = raw.get("company") or {}
        location = raw.get("location") or ""
        jobs.append(Job(
            source="remotejobs",
            source_id=str(raw.get("id") or raw.get("url")),
            company=(company.get("name") if isinstance(company, dict) else str(company)) or "",
            title=html_to_text(raw.get("title", "")),
            url=raw.get("url", "") or "",
            apply_url=raw.get("apply_url") or raw.get("url") or "",
            # We asked for country=IN, so India is an allowed hiring location even when the text is vaguer.
            location_text=f"{location}; India eligible" if location and "india" not in location.lower() else (location or "India eligible"),
            posted_at=parse_date(raw.get("posted_at")),
            salary_min=_num(raw.get("salary_min")),
            salary_max=_num(raw.get("salary_max")),
            salary_currency=(raw.get("salary_currency") or "").upper(),
            salary_period=_period(raw.get("salary_period")),
            salary_text=str(raw.get("salary_text") or ""),
            employment_type=str(raw.get("type") or ""),
            description=html_to_text(raw.get("description")),
            is_remote=True,                 # we asked for workArrangement=remote
        ))
    return jobs


def fetch_remotejobs() -> list[Job]:
    jobs: list[Job] = []
    for page in range(REMOTEJOBS_PAGES):
        data = get_json(REMOTEJOBS_URL, params={"country": "IN", "workArrangement": "remote", "sort": "recent",
                                                "limit": 50, "offset": page * 50})
        jobs.extend(parse_remotejobs(data))
        if not (data.get("pagination") or {}).get("has_more"):
            break
    return jobs


# ---------- Jobgether (JSON API) ----------
JOBGETHER_URL = "https://jobgether.com/api/v1/jobs"
# "anywhere" is the documented no-restriction value. Unknown location values return HTTP 400.
JOBGETHER_LOCATIONS = ["anywhere", "india", "asia"]
JOBGETHER_PAGES = 3                         # 25 jobs per page (the API maximum)


def parse_jobgether(data: dict) -> list[Job]:
    jobs = []
    for raw in data.get("jobs", []) or []:
        location = raw.get("location")
        if isinstance(location, list):
            location = ", ".join(str(l) for l in location)
        remote = str(raw.get("remote", "")).lower()
        functions = raw.get("jobFunctions") or []
        jobs.append(Job(
            source="jobgether",
            source_id=str(raw.get("id") or raw.get("url")),
            company=_name(raw.get("company")),
            title=raw.get("title", "") or "",
            url=raw.get("url", "") or "",
            apply_url=raw.get("url", "") or "",
            location_text=str(location or ""),
            posted_at=parse_date(raw.get("postedAt")),
            salary_text=str(raw.get("salaryRange") or ""),
            employment_type=str(raw.get("contractType") or ""),
            # No description in this API: give the AI what little there is.
            description=" ".join(filter(None, [
                f"Experience: {raw.get('experience')}" if raw.get("experience") else "",
                f"Functions: {', '.join(map(str, functions))}" if functions else "",
                "(Full description not available from this source: open the link.)",
            ])),
            is_remote=False if remote in ("hybrid", "onsite", "on-site", "false") else True,
        ))
    return jobs


def fetch_jobgether() -> list[Job]:
    jobs: list[Job] = []
    for location in JOBGETHER_LOCATIONS:
        for page in range(1, JOBGETHER_PAGES + 1):
            try:
                data = get_json(JOBGETHER_URL, params={"locations": location, "sort": "date", "limit": 25, "page": page},
                                retries=0)
            except RuntimeError as error:
                if "400" in str(error):     # this location value isn't supported: skip it
                    break
                raise
            jobs.extend(parse_jobgether(data))
            if not (data.get("pagination") or {}).get("hasMore"):
                break
    return jobs


# ---------- helpers ----------
def _items(xml_text: str):
    # Some feeds contain a bare "&" (e.g. "R&D"), which is invalid XML. Escape those before parsing.
    xml_text = re.sub(r"&(?!#?\w+;)", "&amp;", xml_text)
    root = ET.fromstring(xml_text.encode("utf-8"))
    return root.iter("item")


def _tag(item, name: str) -> str:
    element = item.find(name)
    return (element.text or "").strip() if element is not None and element.text else ""


def _num(value) -> float | None:
    try:
        number = float(value)
        return number if number > 0 else None
    except (TypeError, ValueError):
        return None


def _period(value) -> str:
    value = str(value or "").lower()
    if "hour" in value:
        return "hour"
    if "month" in value:
        return "month"
    if "week" in value:
        return "week"
    return "year"


def _name(company) -> str:
    if isinstance(company, dict):
        return str(company.get("name") or company.get("title") or "")
    return str(company or "")
