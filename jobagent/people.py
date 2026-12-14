"""Referral finder: people at a company who could refer Jez, with emails when Hunter has them.

Order of who to contact (referrals beat cold applications; HR is the weakest target):
  1. People doing the job's kind of work (project, PMO, delivery, operations, implementation)
  2. Managers and leaders who could be the hiring manager
  3. Any other employee (anyone inside can submit a referral)
  4. Recruiters / talent / HR, last
Hunter.io free plan: 25 searches a month, max 10 emails per search (Dec 2026). One /people call = one search.
Results are cached per company so the same company never costs a second search unless asked.
Free LinkedIn and Google search links are always included; they cost nothing and need no key.

JobAgent only finds people. Jez decides who to contact and sends every message himself.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import quote_plus

import httpx

from jobagent.sources.http import TIMEOUT, USER_AGENT

log = logging.getLogger(__name__)

HUNTER_URL = "https://api.hunter.io/v2/domain-search"
FREE_PLAN_MAX = 10           # Hunter free plan: limit + offset may not exceed 10
CACHE_DAYS = 30

PEER_WORDS = ("project", "pmo", "program", "programme", "delivery", "operations", "implementation",
              "coordinator", "onboarding", "service management", "it operations")
MANAGER_WORDS = ("manager", "head", "director", "lead", "vp", "vice president", "chief")
HR_WORDS = ("recruit", "talent", "hr", "human resources", "people partner", "people operations", "hiring")
TIER_LABEL = {1: "Does this kind of work (best referral)", 2: "Possible hiring manager",
              3: "Other employee (can still refer you)", 4: "Recruiter / HR (last)"}


class PeopleError(Exception):
    """Hunter could not be used (no key, bad key, credits used up, network). The message is safe to show."""


@dataclass
class Person:
    name: str
    position: str = ""
    email: str = ""
    confidence: int | None = None       # Hunter's 0-100 guess that the email is right
    verified: str = ""                  # Hunter verification status: valid / accept_all / unknown / ""
    linkedin: str = ""
    department: str = ""
    seniority: str = ""
    tier: int = 4


@dataclass
class PeopleResult:
    company: str
    domain: str = ""
    pattern: str = ""                   # e.g. {first}.{last}
    people: list[Person] = field(default_factory=list)
    searched_at: str = ""
    note: str = ""                      # why there are no emails, when there are none


def tier_for(position: str, department: str, seniority: str) -> int:
    text = f" {position.lower()} "
    if any(re.search(rf"\b{re.escape(w)}\b", text) for w in HR_WORDS) or department == "hr":
        return 4
    if any(w in text for w in PEER_WORDS) or department == "operations":
        if any(re.search(rf"\b{re.escape(w)}\b", text) for w in MANAGER_WORDS) or seniority == "executive":
            return 2
        return 1
    if any(re.search(rf"\b{re.escape(w)}\b", text) for w in MANAGER_WORDS) or seniority == "executive":
        return 2
    return 3


def rank(people: list[Person]) -> list[Person]:
    """Best referral first; within a tier, the most likely correct email first."""
    for person in people:
        person.tier = tier_for(person.position, person.department, person.seniority)
    return sorted(people, key=lambda p: (p.tier, -(p.confidence or 0), p.name))


def parse_hunter(payload: dict, company: str) -> PeopleResult:
    data = payload.get("data") or {}
    people = []
    for item in data.get("emails") or []:
        if item.get("type") == "generic":          # info@, careers@: not a person
            continue
        name = " ".join(x for x in (item.get("first_name"), item.get("last_name")) if x).strip()
        if not name:
            continue
        linkedin = item.get("linkedin") or ""
        if linkedin and not linkedin.startswith("http"):
            linkedin = f"https://www.linkedin.com/in/{linkedin.strip('/')}"
        people.append(Person(
            name=name, position=item.get("position") or "", email=item.get("value") or "",
            confidence=item.get("confidence"), verified=(item.get("verification") or {}).get("status") or "",
            linkedin=linkedin, department=item.get("department") or "", seniority=item.get("seniority") or "",
        ))
    result = PeopleResult(company=data.get("organization") or company, domain=data.get("domain") or "",
                          pattern=data.get("pattern") or "", people=rank(people),
                          searched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    if not result.domain:
        result.note = "Hunter could not match this company name to a website. Try /people N company.com"
    elif not result.people:
        result.note = "Hunter knows the company but has no named people for it."
    return result


def hunter_search(api_key: str, company: str, domain: str = "") -> PeopleResult:
    """One Hunter Domain Search. The key goes in a header, so it never appears in a URL or a log."""
    if not api_key:
        raise PeopleError("No HUNTER_API_KEY in .env, so no emails. The free search links below still work.")
    params = {"limit": FREE_PLAN_MAX, "type": "personal"}
    params.update({"domain": domain} if domain else {"company": company})
    try:
        with httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT, "X-API-KEY": api_key}) as client:
            response = client.get(HUNTER_URL, params=params)
    except httpx.TransportError as error:
        raise PeopleError(f"Could not reach Hunter ({type(error).__name__}). Check the internet and try again.")
    if response.status_code == 401:
        raise PeopleError("Hunter rejected the API key. Check HUNTER_API_KEY in .env.")
    if response.status_code == 429:
        raise PeopleError("Hunter's free searches for this month are used up. Use the free links below.")
    if response.status_code == 403:
        raise PeopleError("Hunter rate limit hit. Wait a minute and try again.")
    if response.status_code >= 400:
        detail = ""
        try:
            detail = "; ".join(e.get("details", "") for e in response.json().get("errors", []))
        except ValueError:
            pass
        raise PeopleError(f"Hunter error HTTP {response.status_code}. {detail}".strip())
    return parse_hunter(response.json(), company)


def search_links(company: str, title: str = "") -> list[tuple[str, str]]:
    """Free links Jez opens himself. Nothing is scraped; LinkedIn's rules forbid that."""
    roles = '("project manager" OR "project coordinator" OR PMO OR "delivery manager" OR operations)'
    google = f'site:linkedin.com/in "{company}" {roles} India'
    links = [
        ("LinkedIn: people at the company", "https://www.linkedin.com/search/results/people/?keywords="
         + quote_plus(f"{company} project")),
        ("Google: their project/PMO staff on LinkedIn", "https://www.google.com/search?q=" + quote_plus(google)),
        ("Google: their recruiters on LinkedIn", "https://www.google.com/search?q="
         + quote_plus(f'site:linkedin.com/in "{company}" (recruiter OR "talent acquisition")')),
    ]
    if title:
        links.insert(1, ("LinkedIn: same job title there", "https://www.linkedin.com/search/results/people/?keywords="
                         + quote_plus(f"{company} {title}")))
    return links


def format_people(job_num: int, company: str, title: str, result: PeopleResult | None,
                  error: str = "", cached: bool = False, credits_left: int | None = None) -> str:
    lines = [f"👥 Referral contacts for #{job_num} · {company}"]
    if error:
        lines.append(f"⚠️ {error}")
    if result:
        if cached:
            lines.append(f"(saved result from {result.searched_at[:10]}, no credit used; /people {job_num} new to refresh)")
        if result.domain:
            lines.append(f"🌐 {result.domain}" + (f" · email pattern {result.pattern}@{result.domain}" if result.pattern else ""))
        if result.note:
            lines.append(f"ℹ️ {result.note}")
        current = None
        for person in result.people[:8]:
            if person.tier != current:
                current = person.tier
                lines.append(f"\n{['', '①', '②', '③', '④'][person.tier]} {TIER_LABEL[person.tier]}")
            email = person.email or "no email"
            trust = []
            if person.confidence is not None:
                trust.append(f"{person.confidence}%")
            if person.verified:
                trust.append(person.verified)
            lines.append(f"• {person.name} — {person.position or 'title unknown'}\n  ✉️ {email}"
                         + (f" ({', '.join(trust)})" if trust else "")
                         + (f"\n  🔗 {person.linkedin}" if person.linkedin else ""))
    if credits_left is not None:
        lines.append(f"\nHunter searches left this month (JobAgent's count): {credits_left}")
    lines.append("\nFree searches (open on your phone):")
    lines += [f"• {label}: {url}" for label, url in search_links(company, title)]
    lines.append("\nRules: message 3 people, best tier first. Check their LinkedIn shows they still work there. "
                 "Emails under 90% or not 'valid' can bounce. Max ~10 cold emails a day from Gmail. "
                 f"/draft {job_num} writes the messages. You send them yourself.")
    return "\n".join(lines)
