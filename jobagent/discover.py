"""Find and test company career boards, so targets.yaml only holds boards that really work.

  python -m jobagent discover            test every company in config/candidates.yaml, print a table
  python -m jobagent discover --add      ...and append the working ones to config/targets.yaml
  python -m jobagent discover "Deel"     look for one company's board

For a company name it tries the public job APIs of Greenhouse, Lever, Ashby, Workable,
SmartRecruiters, Recruitee and Breezy with slugs made from the name. Workday and Amazon
need the exact slug in candidates.yaml (Workday URLs can't be guessed).
A board is "useful" when at least one job is open to India (India, APAC, Asia, worldwide,
anywhere, or remote with no country). Big names usually fail that test: that's the point of testing.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from jobagent.config import CONFIG_DIR, load_yaml
from jobagent.sources import ats

GUESSABLE = ["greenhouse", "lever", "ashby", "workable", "smartrecruiters", "recruitee", "breezy"]
# "Open to India" = you could be hired while living in India, without a visa or another country's work permit.
INDIA_PLACE = re.compile(r"\b(india|indian|apac|asia|asia[- ]pacific|south asia|bengaluru|bangalore|hyderabad|pune|"
                         r"mumbai|chennai|delhi|gurugram|gurgaon|noida|kochi|kerala)\b", re.IGNORECASE)
ANYWHERE = re.compile(r"\b(worldwide|anywhere|global(?:ly)?|world ?wide|any location|any country)\b", re.IGNORECASE)
# Places that mean "you must live / be allowed to work here" (a US-remote job needs US work authorization)
RESTRICTED = re.compile(r"\b((?i:us|usa|u\.s\.|united states|north america|americas|canada|uk|united kingdom|"
                        r"europe|eu|emea|latam|germany|france|spain|netherlands|ireland|poland|portugal|brazil|"
                        r"mexico|australia|new zealand|japan|tokyo|korea|singapore|philippines)|"
                        r"[A-Z][a-z]+, [A-Z]{2})\b")


@dataclass
class BoardResult:
    company: str
    ats: str = ""
    slug: str = ""
    total: int = 0
    india: int = 0
    fit: int = 0                       # India-open AND a title from your target roles (criteria.yaml)
    remote: int = 0                    # remote jobs of any kind, any country (for a public, all-users catalog)
    samples: list[str] = field(default_factory=list)
    error: str = ""
    note: str = ""


def slugs_for(name: str) -> list[str]:
    base = re.sub(r"\b(inc|llc|ltd|limited|corp|corporation|gmbh|plc|pvt|private)\b\.?", "", name.lower())
    words = re.findall(r"[a-z0-9]+", base)
    if not words:
        return []
    joined, dashed = "".join(words), "-".join(words)
    options = [joined, dashed, words[0]] if len(words) > 1 else [joined]
    return list(dict.fromkeys(options + [name.replace(" ", "")]))


def open_to_india(location: str, title: str = "") -> bool:
    """True only when the posting says India / APAC / Asia, or says worldwide with no country limit."""
    if INDIA_PLACE.search(location) or INDIA_PLACE.search(title):
        return True
    if ANYWHERE.search(location) or ANYWHERE.search(title):
        return not (RESTRICTED.search(location) or RESTRICTED.search(title))
    return False                    # "Remote" alone, or a city/country elsewhere: not proven open to India


_ROLES: dict | None = None


def _roles() -> dict:
    global _ROLES
    if _ROLES is None:
        _ROLES = load_yaml(CONFIG_DIR / "criteria.yaml").get("role_type", {}) or {}
    return _ROLES


def fits_roles(title: str, roles: dict | None = None) -> bool:
    """Same title rules as your scan: one of your target words, and no coding/wrong-field word."""
    roles = _roles() if roles is None else roles
    low = title.lower()
    if not any(re.search(rf"\b{re.escape(w.lower())}", low) for w in roles.get("target_title_words", []) or []):
        return False
    if any(p.lower() in low for p in roles.get("allow_title_phrases", []) or []):
        return True
    return not any(re.search(rf"\b{re.escape(w.lower())}\b", low) for w in roles.get("reject_title_words", []) or [])


def india_jobs(jobs) -> list:
    return [job for job in jobs if job.is_remote is not False and open_to_india(job.location_text, job.title)]


def test_board(company: str, ats_type: str, slug: str) -> BoardResult:
    result = BoardResult(company=company, ats=ats_type, slug=slug)
    try:
        jobs = ats.FETCHERS[ats_type](company, slug)
    except Exception as error:  # noqa: BLE001
        result.error = str(error)[:120]
        return result
    good = india_jobs(jobs)
    fit = [j for j in good if fits_roles(j.title)]
    result.total, result.india, result.fit = len(jobs), len(good), len(fit)
    result.remote = sum(1 for j in jobs if j.is_remote or re.search(r"remote|anywhere|worldwide|distributed",
                                                                    f"{j.location_text} {j.title}", re.I))
    result.samples = [f"{j.title} ({j.location_text[:40]})" for j in (fit or good)[:3]]
    return result


def find_board(company: str, pause: float = 0.3) -> BoardResult:
    """Try every guessable ATS and slug. Return the board with the most India-open jobs (or the biggest)."""
    best = BoardResult(company=company, error="no public board found on the supported systems")
    for ats_type in GUESSABLE:
        for slug in slugs_for(company):
            result = test_board(company, ats_type, slug)
            time.sleep(pause)
            if result.error or result.total == 0:
                continue
            if (result.india, result.total) > (best.india, best.total):
                best = result
            break                      # this ATS answered for this company; don't try more slugs on it
    return best


def run(candidates_file: Path | None = None, add: bool = False, only: str = "") -> list[BoardResult]:
    data = load_yaml(candidates_file or CONFIG_DIR / "candidates.yaml")
    targets = load_yaml(CONFIG_DIR / "targets.yaml").get("companies", []) or []
    have = {(t.get("ats"), str(t.get("slug")).lower()) for t in targets}
    have_names = {str(t.get("name", "")).lower() for t in targets}
    results = []
    for group, entries in (data.get("groups") or {}).items():
        for entry in entries or []:
            entry = entry if isinstance(entry, dict) else {"name": entry}
            name = entry["name"]
            if only and only.lower() not in name.lower():
                continue
            if name.lower() in have_names:
                continue
            if entry.get("ats"):
                result = test_board(name, entry["ats"], str(entry.get("slug", "")))
            else:
                result = find_board(name)
            result.note = group
            if (result.ats, result.slug.lower()) in have:
                continue
            results.append(result)
            print(format_row(result), flush=True)
    if add:
        added = append_targets([r for r in results if r.india > 0 and not r.error])
        print(f"\nAdded {added} boards with at least one India-open job to config/targets.yaml")
    return results


def format_row(r: BoardResult) -> str:
    if r.error:
        return f"❌ {r.company:<28} {r.error}"
    mark = "⭐" if r.fit else ("✅" if r.india else "➖")
    sample = f"  e.g. {r.samples[0]}" if r.samples else ""
    return (f"{mark} {r.company:<28} {r.ats}/{r.slug}: {r.total} jobs, {r.remote} remote, {r.india} open to India, "
            f"{r.fit} fit your roles{sample}")


def append_targets(results: list[BoardResult], path: Path | None = None) -> int:
    path = path or CONFIG_DIR / "targets.yaml"
    if not results:
        return 0
    text = path.read_text(encoding="utf-8")
    lines = [f"\n  # ---- Added by `python -m jobagent discover` on {time.strftime('%Y-%m-%d')} "
             "(each had at least one India-open job that day) ----"]
    count = 0
    for r in results:
        if f"slug: {json.dumps(r.slug)}" in text or re.search(rf"slug: {re.escape(r.slug)}\s*$", text, re.M):
            continue
        lines += [f"  - name: {json.dumps(r.company)}            # {r.note}; {r.india} India-open of {r.total}",
                  f"    ats: {r.ats}", f"    slug: {json.dumps(r.slug)}"]
        count += 1
    if not count:
        return 0
    block = "\n".join(lines) + "\n"
    marker = "\n# Removed "
    text = text.replace(marker, block + marker, 1) if marker in text else text.rstrip("\n") + "\n" + block
    path.write_text(text, encoding="utf-8")
    return count


# ======================================================================================
# Long-running discovery (added 14 Dec 2026): bigger company lists, deadline, parallel, saved results
# ======================================================================================
import csv                                                   # noqa: E402
import io                                                    # noqa: E402
import zipfile                                               # noqa: E402
from concurrent.futures import ThreadPoolExecutor, as_completed  # noqa: E402
from datetime import datetime, timedelta                     # noqa: E402

import httpx                                                 # noqa: E402
import yaml                                                  # noqa: E402

from jobagent.config import DATA_DIR                         # noqa: E402
from jobagent.sources.http import TIMEOUT, USER_AGENT       # noqa: E402

RESULTS_FILE = DATA_DIR / "discover_results.csv"
RESULT_FIELDS = ["tested_at", "company", "group", "ats", "slug", "total", "remote", "india", "fit", "error", "website", "sample"]
# Remote In Tech: community-curated list of remote tech companies (github.com/remoteintech/remote-jobs).
REMOTEINTECH_ZIP = "https://codeload.github.com/remoteintech/remote-jobs/zip/refs/heads/main"
KEEP_REGIONS = {"worldwide", "asia-pacific"}
KEEP_POLICIES = {"fully-remote", "remote-first"}

ATS_PATTERNS = [
    ("greenhouse", re.compile(r"(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_board\?for=)?([A-Za-z0-9_-]+)")),
    ("greenhouse", re.compile(r"greenhouse\.io/embed/job_board(?:/js)?\?for=([A-Za-z0-9_-]+)")),
    ("lever", re.compile(r"(?<!eu\.)jobs\.lever\.co/([A-Za-z0-9_.-]+)")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)")),
    ("workable", re.compile(r"apply\.workable\.com/([A-Za-z0-9_-]+)")),
    ("smartrecruiters", re.compile(r"(?:careers|jobs)\.smartrecruiters\.com/([A-Za-z0-9_-]+)")),
    ("recruitee", re.compile(r"([A-Za-z0-9-]+)\.recruitee\.com")),
    ("breezy", re.compile(r"([A-Za-z0-9-]+)\.breezy\.hr")),
    ("workday", re.compile(r"([a-z0-9-]+\.wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)")),
]
_SKIP_SLUGS = {"embed", "api", "jobs", "careers", "www", "app", "apply"}


def ats_from_text(text: str) -> tuple[str, str] | None:
    """Find a supported job-board link in a URL or a careers page's HTML."""
    for ats_type, pattern in ATS_PATTERNS:
        for match in pattern.finditer(text or ""):
            slug = "/".join(match.groups()) if ats_type == "workday" else match.group(1)
            if slug.lower() not in _SKIP_SLUGS:
                return ats_type, slug
    return None


def load_remoteintech(fetch=None) -> list[dict]:
    """Companies from Remote In Tech that are fully remote / remote-first and hire worldwide or in Asia-Pacific."""
    fetch = fetch or (lambda url: httpx.get(url, timeout=60, headers={"User-Agent": USER_AGENT},
                                            follow_redirects=True).content)
    archive = zipfile.ZipFile(io.BytesIO(fetch(REMOTEINTECH_ZIP)))
    companies = []
    for name in archive.namelist():
        if "/src/companies/" not in name or not name.endswith(".md"):
            continue
        text = archive.read(name).decode("utf-8", errors="ignore")
        match = re.match(r"---\s*\n(.*?)\n---", text, re.S)
        if not match:
            continue
        try:
            meta = yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError:
            continue
        region, policy = str(meta.get("region", "")).lower(), str(meta.get("remote_policy", "")).lower()
        website = str(meta.get("website") or "")
        if region not in KEEP_REGIONS or policy not in KEEP_POLICIES:
            continue
        if re.search(r"\.ca(/|$)", website):                 # Canadian website: your rule says no
            continue
        companies.append({"name": str(meta.get("title") or meta.get("slug")), "website": website,
                          "careers_url": str(meta.get("careers_url") or ""),
                          "group": f"Remote In Tech ({region}, {policy})"})
    return companies


def big_it() -> list[dict]:
    names = ["Atlassian", "Automattic", "Red Hat", "Okta", "Cloudflare", "MongoDB", "HashiCorp", "Dropbox",
             "DigitalOcean", "Zendesk", "Datadog", "Stripe", "Airbnb", "Toptal", "EPAM Systems", "Globant",
             "Thoughtworks", "Freshworks", "Postman", "BrowserStack", "Razorpay", "Zoho", "Atlan", "Whatfix",
             "Hasura", "Appsmith", "Rocket.Chat", "Wingify", "Druva", "Icertis", "Darwinbox", "LeadSquared",
             "Kissflow", "Zeta", "Pine Labs", "Vercel", "Netlify", "Docker", "Kong", "Snyk", "Contentful",
             "Twilio", "Intercom", "Zapier", "Canva", "Figma", "Asana", "Monday.com", "Wrike", "Smartsheet"]
    return [{"name": n, "group": "Big IT / large tech"} for n in names]


def _load_results() -> dict[str, dict]:
    if not RESULTS_FILE.exists():
        return {}
    with RESULTS_FILE.open(encoding="utf-8", newline="") as f:
        return {row["company"].lower(): row for row in csv.DictReader(f)}


def _save_result(r: BoardResult, website: str = "") -> None:
    new = not RESULTS_FILE.exists()
    with RESULTS_FILE.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=RESULT_FIELDS)
        if new:
            writer.writeheader()
        writer.writerow({"tested_at": datetime.now().isoformat(timespec="minutes"), "company": r.company,
                         "group": r.note, "ats": r.ats, "slug": r.slug, "total": r.total, "remote": r.remote, "india": r.india, "fit": r.fit,
                         "error": r.error, "website": website, "sample": r.samples[0] if r.samples else ""})


def check_company(entry: dict) -> BoardResult:
    """careers_url link first (no guessing), then the careers page's HTML, then slug guessing."""
    name = entry["name"]
    for text in (entry.get("ats_hint", ""), entry.get("careers_url", "")):
        found = ats_from_text(text)
        if found:
            result = test_board(name, *found)
            if not result.error:
                return result
    if entry.get("careers_url", "").startswith("http"):
        try:
            with httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
                page = client.get(entry["careers_url"])
            found = ats_from_text(str(page.url)) or ats_from_text(page.text[:500_000])
            if found:
                result = test_board(name, *found)
                if not result.error:
                    return result
        except Exception:  # noqa: BLE001
            pass
    return find_board(name, pause=0.2)


def run_big(sources: list[str], until: str = "", workers: int = 6, add: bool = False, retest: bool = False,
            stop_at: datetime | None = None) -> list[BoardResult]:
    """Test many companies in parallel until a deadline. Results are saved, so a later run continues."""
    entries: list[dict] = []
    if "candidates" in sources:
        data = load_yaml(CONFIG_DIR / "candidates.yaml")
        for group, items in (data.get("groups") or {}).items():
            for item in items or []:
                item = item if isinstance(item, dict) else {"name": item}
                hint = f"{item.get('ats')}:{item.get('slug')}" if item.get("ats") else ""
                entries.append({"name": item["name"], "group": group, "fixed": (item.get("ats"), str(item.get("slug", "")))
                                if hint else None})
    if "bigit" in sources:
        entries += big_it()
    if "remoteintech" in sources:
        print("Downloading the Remote In Tech company list…", flush=True)
        try:
            found = load_remoteintech()
            print(f"Remote In Tech: {len(found)} fully-remote / remote-first companies hiring worldwide or in APAC",
                  flush=True)
            entries += found
        except Exception as error:  # noqa: BLE001
            print(f"⚠️ Could not download the Remote In Tech list ({type(error).__name__}). Skipping it.", flush=True)

    targets = load_yaml(CONFIG_DIR / "targets.yaml").get("companies", []) or []
    blocked = {b.lower() for b in (load_yaml(CONFIG_DIR / "criteria.yaml").get("employer", {})
                                   .get("company_blocklist", []) or [])}
    skip = {str(t.get("name", "")).lower() for t in targets} | blocked
    done = {} if retest else {k: v for k, v in _load_results().items()
                              if v.get("tested_at", "") >= (datetime.now() - timedelta(days=14)).isoformat()}
    seen, todo = set(), []
    for e in entries:
        key = e["name"].lower()
        if key in skip or key in done or key in seen:
            continue
        seen.add(key)
        todo.append(e)
    if stop_at is None and until:
        hour, minute = (int(x) for x in until.split(":"))
        stop_at = datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0)
        if stop_at <= datetime.now():
            stop_at += timedelta(days=1)
    print(f"{len(todo)} companies to test ({len(done)} already tested in the last 14 days are skipped)"
          + (f"; stopping new tests at {stop_at:%H:%M}" if stop_at else ""), flush=True)

    results: list[BoardResult] = []

    def work(entry: dict) -> BoardResult | None:
        if stop_at and datetime.now() >= stop_at:
            return None
        if entry.get("fixed"):
            result = test_board(entry["name"], *entry["fixed"])
        else:
            result = check_company(entry)
        result.note = entry.get("group", "")
        return result

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(work, e): e for e in todo}
        for future in as_completed(futures):
            try:
                result = future.result()
            except Exception as error:  # noqa: BLE001
                print(f"⚠️ {futures[future]['name']}: {error}", flush=True)
                continue
            if result is None:
                continue
            _save_result(result, futures[future].get("website", ""))
            results.append(result)
            print(format_row(result), flush=True)

    good = [r for r in results if r.india > 0 and not r.error]
    fit = [r for r in good if r.fit > 0]
    print(f"\nTested {len(results)} · open to India: {len(good)} · ⭐ with jobs that fit your roles: {len(fit)} "
          f"· saved to {RESULTS_FILE}")
    if add:
        print(f"Added {append_targets(fit)} new boards (⭐ only) to config/targets.yaml")
    return results
