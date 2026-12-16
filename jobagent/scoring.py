"""AI scoring: how well each job fits Jez's confirmed experience.

Several jobs go in one request (fewer requests = less free-tier quota).
The reply must be JSON in a fixed shape; anything else is retried once, then
the job is marked as failed rather than guessed.
"""

from __future__ import annotations

import json
import logging
import re

from jobagent.models import Score
from jobagent.providers import AIRouter
from jobagent.providers.base import ProviderError
from jobagent.text import shorten

log = logging.getLogger(__name__)

SYSTEM = """You are a strict recruiter screening remote jobs for one candidate.
Judge only from the candidate profile and the job text you are given. Never invent facts about the candidate.
Score 0-100 for how likely the candidate is to get an interview:
- 80-100: strong match to the role families and most requirements are covered by the profile.
- 60-79: reasonable match with clear gaps.
- 40-59: stretch.
- 0-39: poor fit, or a requirement the candidate clearly lacks (e.g. 3+ years in a specific tool, coding, a licence).
Penalise heavily: coding/Python/SQL as a core requirement; senior scope; on-site or region-restricted hiring;
work authorization outside India; customer-service/call-centre agent work; night shifts through 2-3 am India time.
Career direction: AI implementation / AI operations. Rank roles that use AI, automation or software
implementation above plain coordination. Cap at 59 any role that is mainly admin or clerical work (project or
office administration, data entry, scheduling, document handling, executive or personal assistant) unless
AI, automation or software implementation is a real part of the job.
Red-flag anything suggesting a Canadian employer, a contractor/employer-of-record set-up, or a scam.
Reply with JSON only."""

SCHEMA_HINT = """Reply with exactly this JSON shape:
{"results": [
  {"job_id": "<the id given>", "score": <integer 0-100>, "role_family": "A" | "B" | "C" | "none",
   "summary": "<one sentence: what the job is>",
   "fit_reasons": ["<short reason grounded in the profile>", ...],
   "gaps": ["<requirement the profile does not show>", ...],
   "red_flags": ["<concern>", ...]}
]}
Include one result per job, in the same order. Max 3 items in each list, each under 15 words."""


def build_prompt(jobs: list, experience: str, role_families: dict, description_chars: int) -> str:
    families = "\n".join(f"{key}: {', '.join(values)}" for key, values in role_families.items())
    parts = [
        "CANDIDATE PROFILE (only these claims are true):\n" + experience.strip(),
        "TARGET ROLE FAMILIES (priority order):\n" + families,
        "JOBS:",
    ]
    for job in jobs:
        parts.append(
            f"--- job_id: {job['id']}\n"
            f"Title: {job['title']}\nCompany: {job['company']}\n"
            f"Hiring location: {job['location_text'] or 'not stated'}\n"
            f"Salary: {job['salary_text'] or 'not stated'}\n"
            f"Description:\n{shorten(job['description'] or '', description_chars)}"
        )
    parts.append(SCHEMA_HINT)
    return "\n\n".join(parts)


def parse_scores(raw: str, expected_ids: list[str]) -> dict[str, Score]:
    """Validate the AI reply. Returns only well-formed results for ids we asked about."""
    data = _load_json(raw)
    results = data.get("results") if isinstance(data, dict) else data
    if not isinstance(results, list):
        raise ValueError("reply has no 'results' list")

    scores: dict[str, Score] = {}
    for item in results:
        if not isinstance(item, dict):
            continue
        job_id = str(item.get("job_id", ""))
        if job_id not in expected_ids:
            continue
        try:
            value = int(round(float(item.get("score"))))
        except (TypeError, ValueError):
            continue
        if not 0 <= value <= 100:
            continue
        family = str(item.get("role_family", "none")).strip().upper()
        scores[job_id] = Score(
            job_id=job_id,
            score=value,
            role_family=family if family in ("A", "B", "C") else "none",
            summary=str(item.get("summary", ""))[:200],
            fit_reasons=_str_list(item.get("fit_reasons")),
            gaps=_str_list(item.get("gaps")),
            red_flags=_str_list(item.get("red_flags")),
        )
    return scores


def score_jobs(rows: list, router: AIRouter, experience: str, criteria: dict) -> tuple[int, list[str]]:
    """Score rows in batches and save them. Returns (number scored, problems)."""
    settings = criteria.get("scoring", {})
    batch_size = max(1, settings.get("batch_size", 6))
    chars = settings.get("description_chars", 2500)
    families = criteria.get("role_families", {})
    db = router.db
    scored, problems = 0, []

    for start in range(0, len(rows), batch_size):
        batch = rows[start: start + batch_size]
        results: dict[str, Score] = {}
        provider = ""
        for attempt in range(2):                       # second try only for jobs the first reply missed
            pending = [row for row in batch if row["id"] not in results]
            if not pending:
                break
            prompt = build_prompt(pending, experience, families, chars)
            try:
                raw, provider = router.complete_json(SYSTEM, prompt)
                results.update(parse_scores(raw, [row["id"] for row in pending]))
            except ProviderError as error:
                problems.append(f"AI unavailable: {error}"[:300])
                return scored, problems                 # every provider is down: stop, retry next scan
            except ValueError as error:
                log.warning("bad AI reply (attempt %d): %s", attempt + 1, error)
                if attempt == 1:
                    problems.append("AI gave an unreadable reply twice for one batch")

        for row in batch:
            if row["id"] in results:
                db.save_score(results[row["id"]], provider)
                scored += 1
            else:
                db.mark_score_failed(row["id"])
    return scored, problems


def _load_json(raw: str):
    text = raw.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start: end + 1])
        raise ValueError(f"not JSON: {error}") from error


def _str_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v)[:150] for v in value if str(v).strip()][:3]
