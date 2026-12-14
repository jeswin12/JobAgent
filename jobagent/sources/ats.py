"""Company career boards on public ATS APIs: Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Breezy, Recruitee.

Companies are listed in config/targets.yaml as  {name, ats, slug}.
These are the employer's own pages, so a posting found here is "on the company page".
"""

from __future__ import annotations

from jobagent.models import Job
import re
from datetime import datetime, timedelta, timezone

from jobagent.sources.http import get_json, post_json
from jobagent.text import html_to_text, parse_date


# ---------- Greenhouse ----------
def parse_greenhouse(data: dict, company: str, slug: str) -> list[Job]:
    jobs = []
    for raw in data.get("jobs", []) or []:
        location = (raw.get("location") or {}).get("name", "") or ""
        jobs.append(Job(
            source=f"greenhouse:{slug}",
            source_id=str(raw.get("id")),
            company=raw.get("company_name") or company,
            title=raw.get("title", "") or "",
            url=raw.get("absolute_url", "") or "",
            apply_url=raw.get("absolute_url", "") or "",
            location_text=location,
            # The list endpoint has no first-published date; updated_at is the best we get.
            posted_at=parse_date(raw.get("first_published") or raw.get("updated_at")),
            description=html_to_text(raw.get("content")),
            is_remote=_looks_remote(location),
        ))
    return jobs


def fetch_greenhouse(company: str, slug: str) -> list[Job]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
    return parse_greenhouse(get_json(url, params={"content": "true"}), company, slug)


# ---------- Lever ----------
def parse_lever(data: list, company: str, slug: str) -> list[Job]:
    jobs = []
    for raw in data or []:
        categories = raw.get("categories") or {}
        locations = categories.get("allLocations") or [categories.get("location") or ""]
        salary = raw.get("salaryRange") or {}
        workplace = (raw.get("workplaceType") or "").lower()
        jobs.append(Job(
            source=f"lever:{slug}",
            source_id=str(raw.get("id")),
            company=company,
            title=raw.get("text", "") or "",
            url=raw.get("hostedUrl", "") or "",
            apply_url=raw.get("applyUrl", "") or raw.get("hostedUrl", "") or "",
            location_text=", ".join(l for l in locations if l),
            posted_at=parse_date(raw.get("createdAt")),
            salary_min=_num(salary.get("min")),
            salary_max=_num(salary.get("max")),
            salary_currency=(salary.get("currency") or "").upper(),
            salary_period=_lever_period(salary.get("interval")),
            employment_type=categories.get("commitment", "") or "",
            description=raw.get("descriptionPlain") or html_to_text(raw.get("description")),
            is_remote=True if workplace == "remote" else (False if workplace in ("on-site", "hybrid") else None),
        ))
    return jobs


def fetch_lever(company: str, slug: str) -> list[Job]:
    url = f"https://api.lever.co/v0/postings/{slug}"
    return parse_lever(get_json(url, params={"mode": "json"}), company, slug)


# ---------- Ashby ----------
def parse_ashby(data: dict, company: str, slug: str) -> list[Job]:
    jobs = []
    for raw in data.get("jobs", []) or []:
        locations = [raw.get("location") or ""]
        locations += [s.get("location", "") for s in raw.get("secondaryLocations") or []]
        workplace = (raw.get("workplaceType") or "").lower()
        comp = raw.get("compensation") or {}
        jobs.append(Job(
            source=f"ashby:{slug}",
            source_id=str(raw.get("id") or raw.get("jobUrl")),
            company=company,
            title=raw.get("title", "") or "",
            url=raw.get("jobUrl", "") or "",
            apply_url=raw.get("applyUrl", "") or raw.get("jobUrl", "") or "",
            location_text=", ".join(l for l in locations if l),
            posted_at=parse_date(raw.get("publishedAt")),
            salary_text=comp.get("compensationTierSummary", "") or "",
            employment_type=raw.get("employmentType", "") or "",
            description=raw.get("descriptionPlain") or html_to_text(raw.get("descriptionHtml")),
            # Ashby's isRemote is also true for Hybrid, so use workplaceType.
            is_remote=True if workplace == "remote" else (False if workplace in ("onsite", "hybrid") else None),
        ))
    return jobs


def fetch_ashby(company: str, slug: str) -> list[Job]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    return parse_ashby(get_json(url, params={"includeCompensation": "true"}), company, slug)


# ---------- Workable ----------
def parse_workable(data: dict, company: str, slug: str) -> list[Job]:
    jobs = []
    for raw in data.get("jobs", []) or []:
        place = ", ".join(p for p in (raw.get("city"), raw.get("state"), raw.get("country")) if p)
        remote = bool(raw.get("telecommuting") or raw.get("remote"))
        jobs.append(Job(
            source=f"workable:{slug}",
            source_id=str(raw.get("shortcode") or raw.get("code") or raw.get("url")),
            company=data.get("name") or company,
            title=raw.get("title", "") or "",
            url=raw.get("url") or raw.get("shortlink") or "",
            apply_url=raw.get("application_url") or raw.get("url") or "",
            location_text=place,
            posted_at=parse_date(raw.get("published_on") or raw.get("created_at")),
            employment_type=raw.get("employment_type", "") or "",
            description=html_to_text(raw.get("description")),
            is_remote=remote or None,
        ))
    return jobs


def fetch_workable(company: str, slug: str) -> list[Job]:
    url = f"https://apply.workable.com/api/v1/widget/accounts/{slug}"
    return parse_workable(get_json(url, params={"details": "true"}), company, slug)


# ---------- SmartRecruiters ----------
def parse_smartrecruiters(data: dict, company: str, slug: str) -> list[Job]:
    jobs = []
    for raw in data.get("content", []) or []:
        place = raw.get("location") or {}
        city = ", ".join(str(x) for x in (place.get("city"), place.get("region"), (place.get("country") or "").upper()) if x)
        remote = place.get("remote")
        hybrid = place.get("hybrid")
        jobs.append(Job(
            source=f"smartrecruiters:{slug}",
            source_id=str(raw.get("id") or raw.get("uuid")),
            company=(raw.get("company") or {}).get("name") or company,
            title=raw.get("name", "") or "",
            url=f"https://jobs.smartrecruiters.com/{slug}/{raw.get('id', '')}",
            apply_url=f"https://jobs.smartrecruiters.com/{slug}/{raw.get('id', '')}",
            location_text=place.get("fullLocation") or (f"{city} (Remote)" if remote else city),
            posted_at=parse_date(raw.get("releasedDate")),
            employment_type=(raw.get("typeOfEmployment") or {}).get("label", "") or "",
            description="(Full description not in the list API: open the link.)",
            is_remote=False if hybrid else (True if remote else None),
        ))
    return jobs


def fetch_smartrecruiters(company: str, slug: str) -> list[Job]:
    url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
    return parse_smartrecruiters(get_json(url, params={"limit": 100}), company, slug)


# ---------- Breezy HR ----------
def parse_breezy(data: list, company: str, slug: str) -> list[Job]:
    jobs = []
    for raw in data or []:
        place = raw.get("location") or {}
        country = place.get("country") or {}
        country = country.get("name", "") if isinstance(country, dict) else str(country)
        text = place.get("name") or ", ".join(x for x in (place.get("city"), country) if x)
        remote = place.get("is_remote")
        jobs.append(Job(
            source=f"breezy:{slug}",
            source_id=str(raw.get("id") or raw.get("friendly_id")),
            company=(raw.get("company") or {}).get("name") or company,
            title=raw.get("name", "") or "",
            url=raw.get("url", "") or "",
            apply_url=raw.get("url", "") or "",
            location_text=f"{text} (Remote)" if remote and "remote" not in text.lower() else text,
            posted_at=parse_date(raw.get("published_date")),
            employment_type=(raw.get("type") or {}).get("name", "") if isinstance(raw.get("type"), dict) else "",
            description=html_to_text(raw.get("description")) or "(Full description not in the list feed: open the link.)",
            is_remote=True if remote else None,
        ))
    return jobs


def fetch_breezy(company: str, slug: str) -> list[Job]:
    return parse_breezy(get_json(f"https://{slug}.breezy.hr/json"), company, slug)


# ---------- Recruitee ----------
def parse_recruitee(data: dict, company: str, slug: str) -> list[Job]:
    jobs = []
    for raw in data.get("offers", []) or []:
        place = raw.get("location") or ", ".join(x for x in (raw.get("city"), raw.get("country")) if x)
        remote, hybrid, onsite = raw.get("remote"), raw.get("hybrid"), raw.get("on_site")
        jobs.append(Job(
            source=f"recruitee:{slug}",
            source_id=str(raw.get("id") or raw.get("slug")),
            company=raw.get("company_name") or company,
            title=raw.get("title", "") or "",
            url=raw.get("careers_url", "") or "",
            apply_url=raw.get("careers_apply_url") or raw.get("careers_url") or "",
            location_text=f"{place} (Remote)" if remote and "remote" not in str(place).lower() else str(place or ""),
            posted_at=parse_date(raw.get("published_at") or raw.get("created_at")),
            employment_type=raw.get("employment_type_code", "") or "",
            description=html_to_text(raw.get("description")),
            is_remote=False if (hybrid or onsite) and not remote else (True if remote else None),
        ))
    return jobs


def fetch_recruitee(company: str, slug: str) -> list[Job]:
    return parse_recruitee(get_json(f"https://{slug}.recruitee.com/api/offers/"), company, slug)


# ---------- Workday (big companies: NVIDIA, Salesforce, Adobe ...) ----------
# slug in targets.yaml = "<tenant>.<wdN>/<site>", copied from the careers URL
#   https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite  ->  nvidia.wd5/NVIDIAExternalCareerSite
WORKDAY_PAGES = 5                    # 20 jobs per page (Workday's maximum)


def workday_posted(text: str, now: datetime | None = None) -> datetime | None:
    """'Posted Today' / 'Posted Yesterday' / 'Posted 3 Days Ago' / 'Posted 30+ Days Ago' -> a date."""
    now = now or datetime.now(timezone.utc)
    low = (text or "").lower()
    if "today" in low:
        return now
    if "yesterday" in low:
        return now - timedelta(days=1)
    match = re.search(r"(\d+)\+?\s+days?", low)
    return now - timedelta(days=int(match.group(1))) if match else None


def parse_workday(data: dict, company: str, slug: str) -> list[Job]:
    host, _, site = slug.partition("/")
    base = f"https://{host}.myworkdayjobs.com/{site}"
    jobs = []
    for raw in data.get("jobPostings", []) or []:
        path = raw.get("externalPath", "") or ""
        remote_type = str(raw.get("remoteType") or "").lower()
        location = raw.get("locationsText", "") or ""
        jobs.append(Job(
            source=f"workday:{host.split('.')[0]}",
            source_id=(raw.get("bulletFields") or [path])[0] or path,
            company=company,
            title=raw.get("title", "") or "",
            url=base + path,
            apply_url=base + path,
            location_text=f"{location} ({raw.get('remoteType')})" if raw.get("remoteType") else location,
            posted_at=workday_posted(raw.get("postedOn", "")),
            description="(Full description not in the list API: open the link.)",
            is_remote=True if "remote" in remote_type else (False if remote_type and "remote" not in remote_type else None),
        ))
    return jobs


def fetch_workday(company: str, slug: str) -> list[Job]:
    host, _, site = slug.partition("/")
    tenant = host.split(".")[0]
    url = f"https://{host}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"
    jobs: list[Job] = []
    for page in range(WORKDAY_PAGES):
        data = post_json(url, {"appliedFacets": {}, "limit": 20, "offset": page * 20, "searchText": "India"})
        found = parse_workday(data, company, slug)
        jobs.extend(found)
        if len(found) < 20:
            break
    return jobs


# ---------- Amazon (amazon.jobs public search) ----------
AMAZON_QUERIES = ["project coordinator", "program coordinator", "operations", "virtual"]


def parse_amazon(data: dict, company: str, slug: str) -> list[Job]:
    jobs = []
    for raw in data.get("jobs", []) or []:
        path = raw.get("job_path", "") or ""
        location = raw.get("normalized_location") or raw.get("location") or ""
        title = raw.get("title", "") or ""
        virtual = "virtual" in f"{title} {location}".lower() or "remote" in f"{title} {location}".lower()
        jobs.append(Job(
            source="amazon:jobs",
            source_id=str(raw.get("id_icims") or raw.get("id") or path),
            company=raw.get("company_name") or company,
            title=title,
            url=f"https://www.amazon.jobs{path}" if path.startswith("/") else path,
            apply_url=f"https://www.amazon.jobs{path}" if path.startswith("/") else path,
            location_text=location,
            posted_at=_amazon_date(raw.get("posted_date")),
            description=html_to_text(" ".join(str(raw.get(k) or "") for k in
                                              ("description", "basic_qualifications", "preferred_qualifications"))),
            is_remote=True if virtual else None,
        ))
    return jobs


def _amazon_date(value) -> datetime | None:
    try:
        return datetime.strptime(str(value).strip(), "%B %d, %Y").replace(tzinfo=timezone.utc)
    except ValueError:
        return parse_date(value)


def fetch_amazon(company: str, slug: str) -> list[Job]:
    jobs: list[Job] = []
    for query in AMAZON_QUERIES:
        data = get_json("https://www.amazon.jobs/en/search.json",
                        params={"base_query": query, "country": slug or "IND", "result_limit": 50, "sort": "recent"})
        jobs.extend(parse_amazon(data, company, slug))
    return jobs


FETCHERS = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "workable": fetch_workable,
    "smartrecruiters": fetch_smartrecruiters,
    "breezy": fetch_breezy,
    "recruitee": fetch_recruitee,
    "workday": fetch_workday,
    "amazon": fetch_amazon,
}


# ---------- helpers ----------
def _looks_remote(location: str) -> bool | None:
    text = location.lower()
    if "remote" in text or "anywhere" in text or "worldwide" in text:
        return True
    return None


def _num(value) -> float | None:
    try:
        number = float(value)
        return number if number > 0 else None
    except (TypeError, ValueError):
        return None


def _lever_period(interval: str | None) -> str:
    interval = (interval or "").lower()
    if "hour" in interval:
        return "hour"
    if "month" in interval:
        return "month"
    return "year" if interval else ""
