"""Hard filters: Jez's non-negotiable rules, checked in plain code before any AI is used.

Rules live in config/criteria.yaml. Keyword checks are blunt on purpose:
when code cannot decide, it FLAGS the job (AI scores it, Jez checks it)
instead of guessing. Every reject and flag records its reason.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from jobagent.models import FilterResult, Job
from jobagent.text import contains_phrase, find_phrase

# "3+ years", "3-5 years", "minimum of 4 years", "at least 5 yrs" ... near the word "experience"
_YEARS = re.compile(
    r"(?:at least|minimum(?: of)?|min\.?)?\s*(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?(?:\+\s*)?(?:years?|yrs?)",
    re.IGNORECASE,
)


def apply_filters(job: Job, criteria: dict, now: datetime | None = None) -> FilterResult:
    result = FilterResult()
    now = now or datetime.now(timezone.utc)
    title = job.title.lower()
    body = f"{job.title}\n{job.description}".lower()

    _check_freshness(job, criteria.get("freshness", {}), now, result)
    _check_remote_and_location(job, criteria.get("location", {}), result)
    _check_employer(job, body, criteria.get("employer", {}), result)
    _check_work_authorization(body, criteria.get("work_authorization", {}),
                              criteria.get("location", {}).get("allowed_scopes", []), result)
    _check_level(title, body, criteria.get("level", {}), result)
    _check_role_type(title, body, criteria.get("role_type", {}), result)
    _check_pay(job, body, criteria.get("pay", {}), result)
    _check_hours(body, criteria.get("hours", {}), result)
    _check_scam(body, criteria.get("scam", {}), result)
    _check_contract(body, criteria.get("contract", {}), result)
    return result


# ---------- individual rules ----------
def _check_freshness(job: Job, rules: dict, now: datetime, result: FilterResult) -> None:
    max_days = rules.get("max_age_days", 7)
    if job.posted_at is None:
        result.flag("posting date unknown: check it is recent")
        return
    age_days = (now - job.posted_at).total_seconds() / 86400
    if age_days > max_days:
        result.reject(f"posted {age_days:.0f} days ago (limit {max_days})")


def _check_remote_and_location(job: Job, rules: dict, result: FilterResult) -> None:
    if job.is_remote is False:
        result.reject("not remote (on-site or hybrid)")
        return

    location = job.location_text.strip().lower()
    allowed = rules.get("allowed_scopes", [])
    vague = rules.get("vague_terms", [])

    place = _place_in_title(job.title, rules)
    if place:
        result.reject(f"title is limited to {place}")
        return

    if any(contains_phrase(location, scope) for scope in allowed):
        return
    if not location or location in vague or location.replace("-", " ") in vague:
        result.flag("hiring location not stated: check India is allowed")
        return
    result.reject(f"location restricted to: {job.location_text.strip()[:80]}")


def _place_in_title(title: str, rules: dict) -> str:
    """A country/region/US city named in the title, unless the title also says India/APAC/worldwide."""
    lowered = title.lower()
    if any(contains_phrase(lowered, ok) for ok in rules.get("allowed_scopes", [])):
        return ""
    for place in rules.get("title_places", []):
        if contains_phrase(lowered, place):
            return place.title()
    for code in rules.get("title_place_codes", []):
        if re.search(rf"(?<![A-Za-z]){re.escape(code)}(?![A-Za-z])", title):
            return code
    return ""


def _check_employer(job: Job, body: str, rules: dict, result: FilterResult) -> None:
    company = job.company.strip().lower()
    if any(company == blocked.lower() for blocked in rules.get("company_blocklist", []) or []):
        result.reject(f"{job.company} is on your blocklist (Canadian or excluded employer)")
        return
    for phrase in rules.get("hidden_employer_phrases", []):
        if contains_phrase(body, phrase):
            result.asks.append("Real employer is hidden (agency/aggregator post): find out who it is and confirm it is not Canadian")
            break
    for signal in rules.get("canadian_signals", []):
        if contains_phrase(body, signal):
            result.flag(f"may be a Canadian employer ('{signal}'): check HQ")
            return


_OK_AFTER = ("any country", "your country", "country of residence", "country where you", "where you live", "you reside")


def _check_work_authorization(body: str, rules: dict, allowed_scopes: list[str], result: FilterResult) -> None:
    for phrase in rules.get("reject_phrases", []):
        if contains_phrase(body, phrase):
            result.reject(f"needs '{phrase}'")
            return

    for phrase in rules.get("country_phrases", []):
        position = find_phrase(body, phrase)
        while position != -1:
            following = body[position + len(phrase): position + len(phrase) + 60]
            fine = any(contains_phrase(following, scope) for scope in allowed_scopes) or any(w in following for w in _OK_AFTER)
            if not fine:
                result.reject(f"work authorization/residency outside India: '{phrase}{following[:40].rstrip()}'")
                return
            next_position = find_phrase(body[position + 1:], phrase)
            position = -1 if next_position == -1 else position + 1 + next_position

    for phrase in rules.get("flag_phrases", []):
        if contains_phrase(body, phrase):
            result.flag(f"mentions '{phrase}': check it does not apply to you")
            return


def _check_level(title: str, body: str, rules: dict, result: FilterResult) -> None:
    flagged_title = False
    for phrase in rules.get("flag_title_phrases", []):
        if contains_phrase(title, phrase):
            flagged_title = True
            result.flag(f"title '{phrase}': check it is a junior role")
            break

    for word in rules.get("reject_title_words", []):
        if word == "manager" and flagged_title:
            continue                 # "Project Manager" titles are flagged above, not rejected
        if contains_phrase(title, word):
            result.reject(f"seniority in title ('{word}')")
            return

    minimum = required_years(body)
    max_years = rules.get("max_required_years", 3)
    if minimum is not None and minimum > max_years:
        result.reject(f"asks for {minimum}+ years of experience (limit {max_years})")


def required_years(text: str) -> int | None:
    """Smallest 'N years' figure that appears near the word 'experience'. None if not stated."""
    found = []
    for match in _YEARS.finditer(text):
        window = text[max(0, match.start() - 80): match.end() + 80].lower()
        if "experience" not in window:
            continue
        years = int(match.group(1))
        if 0 < years <= 20:
            found.append(years)
    return min(found) if found else None


def _check_role_type(title: str, body: str, rules: dict, result: FilterResult) -> None:
    for phrase in rules.get("reject_teer4_title_phrases", []):
        if contains_phrase(title, phrase):
            result.reject(f"customer-service/call-centre role (TEER 4, does not count for PR): '{phrase}'")
            return

    allowed = any(contains_phrase(title, p) for p in rules.get("allow_title_phrases", []))
    if not allowed:
        for word in rules.get("reject_title_words", []):
            if contains_phrase(title, word):
                result.reject(f"not your field or coding-primary ('{word}' in title)")
                return

    targets = rules.get("target_title_words", [])
    if targets and not any(contains_phrase(title, word) for word in targets):
        result.reject("not one of your target roles (title has none of your target words)")
        return

    for phrase in rules.get("side_income_title_phrases", []):
        if contains_phrase(title, phrase):
            result.labels.append("side income only: does not count for PR")
            break

    for language in rules.get("other_languages", []):
        patterns = (
            f"fluent in {language}", f"fluency in {language}", f"native {language}",
            f"{language} speaker", f"{language} required", f"{language} is required",
            f"proficient in {language}", f"proficiency in {language}",
        )
        if any(contains_phrase(body, p) for p in patterns):
            result.reject(f"requires {language.title()}")
            return


def _check_pay(job: Job, body: str, rules: dict, result: FilterResult) -> None:
    for phrase in rules.get("reject_phrases", []):
        if contains_phrase(body, phrase):
            result.reject(f"pay: '{phrase}'")
            return

    yearly_inr = yearly_pay_in_inr(job, rules.get("fx_to_inr", {}))
    floor = rules.get("floor_inr_lpa", 8) * 100_000
    if yearly_inr is None:
        if job.salary_text:
            result.asks.append(f"Salary stated as '{job.salary_text[:60]}': check it is at least ₹{rules.get('floor_inr_lpa', 8)} LPA")
        else:
            result.asks.append("Salary not stated: ask in first screen")
        return
    top, bottom = yearly_inr
    if top < floor * rules.get("reject_margin", 0.9):
        result.reject(f"pay about ₹{top / 100_000:.1f} LPA, below your ₹{rules.get('floor_inr_lpa', 8)} LPA floor")
    elif bottom < floor:
        result.asks.append(f"Pay range straddles ₹{rules.get('floor_inr_lpa', 8)} LPA: confirm where you'd land")


def yearly_pay_in_inr(job: Job, fx: dict) -> tuple[float, float] | None:
    """(top, bottom) of the stated range as yearly INR, or None if unknown."""
    if not job.salary_max and not job.salary_min:
        return None
    rate = fx.get((job.salary_currency or "").upper())
    if rate is None:
        return None
    per_year = {"year": 1, "month": 12, "week": 52, "hour": 2080}.get(job.salary_period or "year", 1)
    top = (job.salary_max or job.salary_min) * per_year * rate
    bottom = (job.salary_min or job.salary_max) * per_year * rate
    return top, bottom


def _check_hours(body: str, rules: dict, result: FilterResult) -> None:
    for phrase in rules.get("reject_phrases", []):
        if contains_phrase(body, phrase):
            result.reject(f"hours: '{phrase}' (max 5 days)")
            return
    for phrase in rules.get("night_phrases", []):
        if contains_phrase(body, phrase):
            result.asks.append(f"Mentions '{phrase}': confirm shift ends by 2 am IST or starts 3 am+ IST")
            return
    result.asks.append("Shift timing not stated: ask in first screen")


def _check_scam(body: str, rules: dict, result: FilterResult) -> None:
    for phrase in rules.get("reject_phrases", []):
        if contains_phrase(body, phrase):
            result.reject(f"scam signal: '{phrase}'")
            return


def _check_contract(body: str, rules: dict, result: FilterResult) -> None:
    for phrase in rules.get("contractor_phrases", []):
        if contains_phrase(body, phrase):
            result.asks.append(f"Contractor/EOR set-up ('{phrase}'): check with your immigration lawyer")
            return
