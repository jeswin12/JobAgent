"""Employer-page check: confirm remote status and posting age on the EMPLOYER's own page.

Why: job boards and aggregators (Jobgether especially) relabel jobs. ModMed #4127 was
"remote, posted yesterday" on Jobgether but "Onsite Hyderabad, posted 30+ days ago" on
ModMed's own page. Board labels are hints; only the employer's page is evidence.

How, in order of trust:
  1. Company ATS APIs (Lever, Ashby, Greenhouse, Workday): structured workplace type and dates.
  2. schema.org JobPosting data inside the page (what Google for Jobs reads): datePosted,
     jobLocationType = TELECOMMUTE for fully remote jobs.
  3. Labelled text on the page ("Workplace type: Hybrid", "Posted 30+ Days Ago").
To find the employer page for a board job: the board's apply link, then ATS links inside the
board page, then the company's public ATS board searched by job title.

Outcome:  structured evidence of hybrid/on-site or too old  -> reject
          vaguer evidence (office-only address, "hybrid" in the text) -> flag
          no employer page found                              -> flag "not verified"
Nothing here ever applies or sends anything.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

from jobagent.models import Job
from jobagent.sources.http import get_json, head_or_get
from jobagent.text import html_to_text, parse_date

log = logging.getLogger(__name__)

ATS_HOSTS = (
    "myworkdayjobs.com", "myworkdaysite.com", "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com",
    "smartrecruiters.com", "icims.com", "bamboohr.com", "jobvite.com", "recruitee.com", "breezy.hr",
    "teamtailor.com", "personio.de", "personio.com", "successfactors.com", "successfactors.eu", "oraclecloud.com",
    "taleo.net", "dayforcehcm.com", "paylocity.com", "rippling.com", "applytojob.com", "pinpointhq.com",
    "eightfold.ai", "zohorecruit.com", "freshteam.com", "keka.com", "darwinbox.in",
)
# Boards and aggregators: never treat these as the employer
NOT_EMPLOYER = ("jobgether.com", "jobs.lever.co/jobgether", "himalayas.app", "remotive.com", "workingnomads.com",
                "weworkremotely.com", "jobicy.com", "realworkfromanywhere.com", "remoteok.com", "linkedin.com",
                "indeed.com", "glassdoor.", "naukri.com")
GONE_MARKERS = (
    "this job is no longer available", "job not found", "no longer accepting applications",
    "position has been filled", "this position is closed", "job has expired", "posting has closed",
    "the job you are looking for is no longer", "this job posting is no longer active",
)
# "Workplace type: Hybrid", "Work model - On-site", "Location type: Remote" ...
_LABELLED_MODE = re.compile(
    r"(?:workplace(?:\s+type)?|work(?:ing)?\s+(?:model|arrangement|mode|style|type|location)|location\s+type|"
    r"remote\s+type|job\s+type|work\s+setting)\s*[:\-–]?\s*(fully\s+remote|remote|hybrid|on[\s-]?site|in[\s-]office|office[\s-]based)",
    re.IGNORECASE)
_HYBRID_TEXT = re.compile(
    r"\b(?:this is an? (?:hybrid|on[\s-]?site|office[\s-]based) (?:role|position|job)|"
    r"hybrid (?:role|position|work(?:ing)? (?:model|arrangement|schedule))|"
    r"\d\s*(?:days?|x) (?:a|per) week (?:in|at|from) (?:the|our) office|"
    r"(?:must|required to|expected to) (?:work|be) (?:from|in|at) (?:the|our) office|"
    r"work from (?:the|our) office)\b", re.IGNORECASE)
_WORKDAY_POSTED = re.compile(r"posted\s+(today|yesterday|(\d+)\+?\s+days?\s+ago)", re.IGNORECASE)


@dataclass
class Evidence:
    """What the employer's own page says. Empty fields = the page didn't say."""
    url: str
    how: str                            # "workday api", "lever api", "json-ld", "page text"...
    mode: str = ""                      # remote / hybrid / onsite / ""
    mode_strong: bool = False           # True when it came from a structured field, not loose text
    posted_at: datetime | None = None
    posted_min_days: int | None = None  # Workday "Posted 30+ Days Ago" -> 30
    office_only: str = ""               # a street/city address with no remote marker
    text: str = ""


@dataclass
class Verdict:
    live: bool | None = None            # False = posting is gone
    verified: bool = False              # True = we read the employer's own page
    employer_url: str = ""
    how: str = ""
    rejects: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


# ---------- public entry point ----------
def verify_job(job: Job, max_age_days: int = 7, now: datetime | None = None) -> Verdict:
    now = now or datetime.now(timezone.utc)
    verdict = Verdict()

    if job.source.startswith("lever:jobgether") or "jobgether" in job.company.lower():
        # Jez's decision 14 Dec 2026: skip these. The employer is hidden, so the no-Canadian-employer rule
        # can't be checked and there is nobody to ask for a referral.
        verdict.rejects.append("real employer hidden behind Jobgether (partner company): skipped by your rule")
    elif ":" in job.source:              # greenhouse:x, lever:x ... = already the employer's own API
        verdict.live, verdict.verified, verdict.employer_url, verdict.how = True, True, job.url, "company ATS"
        _judge(Evidence(url=job.url, how="company ATS", text=job.description), verdict, max_age_days, now)
        return verdict

    board_html = ""
    if job.url:
        try:
            response = head_or_get(job.url)
            gone = _gone(job.url, response)
            if gone:
                verdict.live = False
                return verdict
            verdict.live = True if response.status_code < 400 else None
            board_html = response.text[:400_000] if response.status_code < 400 else ""
        except Exception as error:  # noqa: BLE001 - network trouble: don't drop the job on a guess
            log.info("board page failed for %s: %s", job.url, error)

    _board_date_check(board_html, job, verdict, max_age_days, now)

    evidence = None
    for url in _employer_candidates(job, board_html):
        evidence = _evidence_from_url(url)
        if evidence:
            break
    if evidence is None and job.company and "jobgether" not in job.company.lower():
        evidence = _search_company_ats(job)

    if evidence is None:
        verdict.flags.append("not verified on the employer's own page: open their careers page and check "
                             f"it says Remote and was posted in the last {max_age_days} days")
        return verdict

    if evidence.how.endswith("gone"):
        verdict.live = False
        verdict.employer_url = evidence.url
        verdict.rejects.append("employer page says the job is closed")
        return verdict
    verdict.verified, verdict.employer_url, verdict.how = True, evidence.url, evidence.how
    _judge(evidence, verdict, max_age_days, now)
    return verdict


# ---------- judging ----------
def _judge(ev: Evidence, verdict: Verdict, max_age_days: int, now: datetime) -> None:
    if ev.mode in ("hybrid", "onsite"):
        label = "Hybrid" if ev.mode == "hybrid" else "On-site"
        (verdict.rejects if ev.mode_strong else verdict.flags).append(f"employer page says {label}")
    elif ev.mode != "remote":
        if ev.office_only:
            verdict.flags.append(f"employer page lists only an office location ({ev.office_only[:60]}), "
                                 "no remote marker: may be on-site")
        if ev.text and _HYBRID_TEXT.search(ev.text):
            verdict.flags.append(f"employer text mentions office work: '{_HYBRID_TEXT.search(ev.text).group(0)}'")

    if ev.posted_at:
        age = (now - ev.posted_at).total_seconds() / 86400
        if age > max_age_days:
            shown = f"{age:.1f}" if age < 10 else f"{age:.0f}"     # 7.4 days, not a rounded "7"
            verdict.rejects.append(f"employer page shows it was posted {shown} days ago (limit: older than "
                                   f"{max_age_days} days)")
    elif ev.posted_min_days is not None and ev.posted_min_days > max_age_days:
        verdict.rejects.append(f"employer page says posted {ev.posted_min_days}+ days ago (limit: older than "
                               f"{max_age_days} days)")


def _board_date_check(board_html: str, job: Job, verdict: Verdict, max_age_days: int, now: datetime) -> None:
    """Boards re-date old jobs in their feeds (Himalayas' API said 15 Dec for a job its own page called 13 days
    old). The board's job page usually carries the real date, so check it too."""
    if not board_html:
        return
    posting = _json_ld_posting(board_html)
    posted = parse_date(posting.get("datePosted")) if posting else None
    if posted:
        age = (now - posted).total_seconds() / 86400
        if age > max_age_days:
            verdict.rejects.append(f"job board page says posted {age:.0f} days ago, not "
                                   f"{job.posted_at:%d %b} as its feed claimed (limit: older than {max_age_days} days)"
                                   if job.posted_at else
                                   f"job board page says posted {age:.0f} days ago (limit: older than {max_age_days} days)")
        return
    days = _posted_days(re.sub(r"(?s)<[^>]+>", " ", board_html)[:20000])
    if days is not None and days > max_age_days:
        # page text, not structured data: could be a "similar jobs" box, so flag rather than reject
        verdict.flags.append(f"job board page text says posted {days} days ago: check the real date")


# ---------- finding the employer page ----------
def _is_ats(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    low = url.lower()
    return any(h in host for h in ATS_HOSTS) and not any(n in low for n in NOT_EMPLOYER)


def _is_board(url: str) -> bool:
    return any(n in url.lower() for n in NOT_EMPLOYER)


def _employer_candidates(job: Job, board_html: str) -> list[str]:
    found: list[str] = []
    if job.url and (job.source == "manual" or _is_ats(job.url)):      # a link you sent with /check
        found.append(job.url)
    if job.apply_url and job.apply_url not in found and job.apply_url != job.url and not _is_board(job.apply_url):
        found.append(job.apply_url)
    for href in re.findall(r"""href=["']([^"'#]+)["']""", board_html):
        href = urljoin(job.url, href.replace("&amp;", "&"))
        if _is_ats(href) and href not in found:
            found.append(href)
    for url in re.findall(r"https?://[^\s\"'<>\\]+", board_html):       # links inside JSON blobs
        if _is_ats(url) and url not in found:
            found.append(url)
    return found[:4]


def _evidence_from_url(url: str) -> Evidence | None:
    try:
        host = urlparse(url).netloc.lower()
        if "myworkdayjobs.com" in host or "myworkdaysite.com" in host:
            return _workday(url) or _page(url)
        if "lever.co" in host:
            return _lever(url) or _page(url)
        if "greenhouse.io" in host:
            return _greenhouse(url) or _page(url)
        if "ashbyhq.com" in host:
            return _ashby(url) or _page(url)
        return _page(url)
    except Exception as error:  # noqa: BLE001
        log.info("employer check failed for %s: %s", url, error)
        return None


# ---------- ATS-specific readers ----------
def _workday(url: str) -> Evidence | None:
    """https://{tenant}.wd1.myworkdayjobs.com/[en-US/]{site}/job/{...} -> public CXS JSON."""
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    if "job" not in parts:
        return None
    if parts and re.fullmatch(r"[a-z]{2}-[A-Z]{2}", parts[0]):
        parts = parts[1:]
    tenant = parsed.netloc.split(".")[0]
    site, rest = parts[0], parts[parts.index("job"):]
    api = f"{parsed.scheme}://{parsed.netloc}/wday/cxs/{tenant}/{site}/" + "/".join(rest)
    data = get_json(api, retries=1)
    info = data.get("jobPostingInfo") or {}
    if not info:
        return None
    mode, strong = _mode_word(str(info.get("remoteType") or "")), True
    posted_min = _posted_days(str(info.get("postedOn") or ""))
    location = " ".join(str(x) for x in (info.get("location"), *(info.get("additionalLocations") or [])) if x)
    if not mode:
        mode, strong = _mode_word(location), False
    return Evidence(url=url, how="workday api", mode=mode, mode_strong=strong and bool(mode),
                    posted_at=parse_date(info.get("startDate")), posted_min_days=posted_min,
                    office_only="" if mode else location, text=html_to_text(info.get("jobDescription")))


def _lever(url: str) -> Evidence | None:
    match = re.search(r"lever\.co/([^/]+)/([0-9a-f-]{36})", url)
    if not match:
        return None
    raw = get_json(f"https://api.lever.co/v0/postings/{match.group(1)}/{match.group(2)}", retries=1)
    workplace = (raw.get("workplaceType") or "").lower()
    mode = {"remote": "remote", "hybrid": "hybrid", "on-site": "onsite", "onsite": "onsite"}.get(workplace, "")
    return Evidence(url=url, how="lever api", mode=mode, mode_strong=bool(mode), posted_at=parse_date(raw.get("createdAt")),
                    text=raw.get("descriptionPlain") or "")


def _greenhouse(url: str) -> Evidence | None:
    match = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([^/?&]+)/jobs/(\d+)", url) or \
        re.search(r"[?&]for=([^&]+).*?[?&]token=(\d+)", url)
    if not match:
        return None
    raw = get_json(f"https://boards-api.greenhouse.io/v1/boards/{match.group(1)}/jobs/{match.group(2)}", retries=1)
    location = (raw.get("location") or {}).get("name", "") or ""
    text = html_to_text(raw.get("content"))
    labelled = _LABELLED_MODE.search(text)
    mode = _mode_word(location) or (_mode_word(labelled.group(1)) if labelled else "")
    return Evidence(url=url, how="greenhouse api", mode=mode, mode_strong=bool(mode),
                    posted_at=parse_date(raw.get("first_published") or raw.get("updated_at")),
                    office_only="" if mode else location, text=text)


def _ashby(url: str) -> Evidence | None:
    match = re.search(r"ashbyhq\.com/([^/?]+)/([0-9a-f-]{36})", url)
    if not match:
        return None
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{match.group(1)}", retries=1)
    for raw in data.get("jobs", []) or []:
        if match.group(2) in (raw.get("id") or "") or match.group(2) in (raw.get("jobUrl") or ""):
            workplace = (raw.get("workplaceType") or "").lower()
            mode = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}.get(workplace, "")
            return Evidence(url=url, how="ashby api", mode=mode, mode_strong=bool(mode),
                            posted_at=parse_date(raw.get("publishedAt")), text=raw.get("descriptionPlain") or "")
    return Evidence(url=url, how="ashby api gone")


def _page(url: str) -> Evidence | None:
    """Any careers page: schema.org JobPosting first, then labelled text."""
    response = head_or_get(url)
    if response.status_code in (404, 410) or _gone(url, response):
        return Evidence(url=url, how="page gone")
    if response.status_code >= 400:
        return None
    html = response.text[:600_000]
    posting = _json_ld_posting(html)
    text = html_to_text(re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html))
    if posting:
        location_type = json.dumps(posting.get("jobLocationType", "")).upper()
        mode = "remote" if "TELECOMMUTE" in location_type else ""
        labelled = _LABELLED_MODE.search(text)
        if labelled and _mode_word(labelled.group(1)) in ("hybrid", "onsite"):
            mode = _mode_word(labelled.group(1))
        return Evidence(url=url, how="json-ld", mode=mode, mode_strong=bool(mode),
                        posted_at=parse_date(posting.get("datePosted")),
                        office_only="" if mode else _address(posting.get("jobLocation")),
                        text=html_to_text(posting.get("description")) or text[:8000])
    if len(text) < 300:
        return None                     # JavaScript shell or login wall: nothing to read
    labelled = _LABELLED_MODE.search(text)
    mode = _mode_word(labelled.group(1)) if labelled else ""
    days = _posted_days(text)
    if not mode and days is None:
        return None                     # page readable but says nothing useful: don't claim "verified"
    return Evidence(url=url, how="page text", mode=mode, mode_strong=bool(mode), posted_min_days=days, text=text[:8000])


# ---------- company ATS search (no link found on the board) ----------
def _slugs(company: str) -> list[str]:
    base = re.sub(r"\b(inc|llc|ltd|limited|corp|corporation|co|gmbh|plc|pvt|private|technologies|group)\b\.?",
                  "", company.lower())
    words = re.findall(r"[a-z0-9]+", base)
    if not words:
        return []
    return list(dict.fromkeys(["".join(words), "-".join(words)]))


def _same_title(a: str, b: str) -> bool:
    norm = lambda s: " ".join(re.findall(r"[a-z0-9]+", s.lower()))  # noqa: E731
    return norm(a) == norm(b) or (len(norm(a)) > 8 and (norm(a) in norm(b) or norm(b) in norm(a)))


def _search_company_ats(job: Job) -> Evidence | None:
    for slug in _slugs(job.company):
        for reader in (_search_lever, _search_ashby, _search_greenhouse, _search_smartrecruiters):
            try:
                found = reader(slug, job.title)
            except Exception:  # noqa: BLE001 - 404 = company not on that ATS
                continue
            if found:
                return found
    return None


def _search_lever(slug: str, title: str) -> Evidence | None:
    for raw in get_json(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"}, retries=0) or []:
        if _same_title(raw.get("text", ""), title):
            return _lever(raw.get("hostedUrl", ""))
    return None


def _search_ashby(slug: str, title: str) -> Evidence | None:
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", retries=0)
    for raw in data.get("jobs", []) or []:
        if _same_title(raw.get("title", ""), title):
            workplace = (raw.get("workplaceType") or "").lower()
            mode = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}.get(workplace, "")
            return Evidence(url=raw.get("jobUrl", ""), how="ashby api", mode=mode, mode_strong=bool(mode),
                            posted_at=parse_date(raw.get("publishedAt")), text=raw.get("descriptionPlain") or "")
    return None


def _search_greenhouse(slug: str, title: str) -> Evidence | None:
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", retries=0)
    for raw in data.get("jobs", []) or []:
        if _same_title(raw.get("title", ""), title):
            return _greenhouse(raw.get("absolute_url", "") + "") or None
    return None


def _search_smartrecruiters(slug: str, title: str) -> Evidence | None:
    data = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings", params={"q": title}, retries=0)
    for raw in data.get("content", []) or []:
        if _same_title(raw.get("name", ""), title):
            place = raw.get("location") or {}
            mode = "hybrid" if place.get("hybrid") else ("remote" if place.get("remote") else "")
            city = ", ".join(str(x) for x in (place.get("city"), place.get("country")) if x)
            return Evidence(url=f"https://jobs.smartrecruiters.com/{slug}/{raw.get('id', '')}", how="smartrecruiters api",
                            mode=mode, mode_strong=bool(mode), posted_at=parse_date(raw.get("releasedDate")),
                            office_only="" if mode else city)
    return None


# ---------- small helpers ----------
def _gone(url: str, response) -> bool:
    if response.status_code in (404, 410):
        return True
    original, final = urlparse(url), urlparse(str(response.url))
    if final.path.rstrip("/") != original.path.rstrip("/"):
        moved_to = final.path.lower()
        if any(p in moved_to for p in ("/search", "/jobs/api", "/jobs?")) or moved_to in ("", "/", "/jobs"):
            return True
    page = response.text[:200_000].lower() if response.status_code < 400 else ""
    return any(marker in page for marker in GONE_MARKERS)


def _mode_word(text: str) -> str:
    low = text.lower()
    if "hybrid" in low:
        return "hybrid"
    if re.search(r"on[\s-]?site|in[\s-]office|office[\s-]based", low):
        return "onsite"
    if "remote" in low:
        return "remote"
    return ""


def _posted_days(text: str) -> int | None:
    match = _WORKDAY_POSTED.search(text)
    if not match:
        return None
    word = match.group(1).lower()
    if word == "today":
        return 0
    if word == "yesterday":
        return 1
    return int(match.group(2))


def _json_ld_posting(html: str) -> dict | None:
    for block in re.findall(r"(?is)<script[^>]*application/ld\+json[^>]*>(.*?)</script>", html):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                kind = item.get("@type")
                if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                    return item
                stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
            elif isinstance(item, list):
                stack.extend(item)
    return None


def _address(location) -> str:
    places = location if isinstance(location, list) else [location]
    out = []
    for place in places:
        if not isinstance(place, dict):
            continue
        address = place.get("address") or {}
        if isinstance(address, dict):
            bits = [address.get("addressLocality"), address.get("addressRegion"), _country(address.get("addressCountry"))]
            text = ", ".join(str(b) for b in bits if b)
            if text:
                out.append(text)
    return "; ".join(out)


def _country(value) -> str:
    return value.get("name", "") if isinstance(value, dict) else (value or "")
