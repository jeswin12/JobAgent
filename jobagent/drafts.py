"""Outreach drafts: three people to contact for every job Jez applies to.

For each person: a LinkedIn invite note (200 characters max on the free plan)
and a longer message. Drafts use only claims from config/experience.md and
never contain placeholder brackets. Jez sends every message himself.
"""

from __future__ import annotations

import json
import re

from jobagent.providers import AIRouter
from jobagent.providers.base import ProviderError
from jobagent.scoring import _load_json
from jobagent.text import shorten

INVITE_LIMIT = 200
PEOPLE = [
    ("recruiter", "Recruiter / HR / talent partner"),
    ("hiring_manager", "Likely hiring manager"),
    ("team_member", "Team member or senior leader on the team"),
]

SYSTEM = """You write short, warm, professional outreach notes for a job seeker who has JUST APPLIED to the job.
Rules:
- Use ONLY facts from the candidate profile, in the profile's own wording. Never upgrade a verb
  (logged/triaged stays logged/triaged, never "managed"; attended sprint planning stays attended, never "led").
  Never invent numbers, tools, employers, duties or results.
- Make every note specific to THIS company: pick one real detail from the job text (what the company
  does, its customers, or a named responsibility) and connect it to one matching fact from the profile.
- Where the job touches AI, automation, tools or process improvement, mention the candidate's own
  AI work (Hair Nutri, an AI app he built and shipped) in one short clause.
- Say he has applied; do not ask about timelines or hiring stages.
- Never use placeholder brackets like [Name] or {company}; open with "Hi," with no name.
- Sign every message "Jeswin Joy". No flattery, no buzzwords ("align well", "love to connect"), no emojis.
Reply with JSON only."""

SHAPE = """Reply with exactly this JSON shape:
{"recruiter": {"invite": "...", "message": "..."},
 "hiring_manager": {"invite": "...", "message": "..."},
 "team_member": {"invite": "...", "message": "..."}}
Rules: each "invite" is under 190 characters including spaces, mentions the exact job title and one
specific hook. Each "message" is 60-110 words, mentions the exact job title, one company-specific detail,
one or two proof points from the profile, and ends with one easy question suited to that person
(recruiter: anything else useful to share for the application; hiring manager: what success looks like
in the first 90 days; team member: what the day-to-day looks like)."""


def build_prompt(job, experience: str) -> str:
    return (
        "CANDIDATE PROFILE (only these claims are true):\n" + experience.strip() + "\n\n"
        f"JOB:\nTitle: {job['title']}\nCompany: {job['company']}\n"
        f"Description:\n{shorten(job['description'] or '', 2000)}\n\n"
        "Write notes to: (1) the recruiter/HR, (2) the likely hiring manager, (3) a team member or senior leader.\n\n"
        + SHAPE
    )


def problems_in(drafts: dict) -> list[str]:
    """Rule checks the code can do itself."""
    problems = []
    for key, _ in PEOPLE:
        item = drafts.get(key)
        if not isinstance(item, dict) or not item.get("invite") or not item.get("message"):
            problems.append(f"{key}: missing invite or message")
            continue
        if len(item["invite"]) > INVITE_LIMIT:
            problems.append(f"{key}: invite is {len(item['invite'])} characters (limit {INVITE_LIMIT})")
        for field in ("invite", "message"):
            if re.search(r"\[[^\]]*\]|\{[^}]*\}|<[^>]*>", item[field]):
                problems.append(f"{key}: {field} contains a placeholder")
    return problems


def make_drafts(job, router: AIRouter, experience: str) -> tuple[dict, list[str], str]:
    """Return (drafts, remaining_problems, provider). Retries once if the rules are broken."""
    prompt = build_prompt(job, experience)
    drafts: dict = {}
    problems: list[str] = ["no reply"]
    provider = ""
    for _ in range(2):
        try:
            raw, provider = router.complete_json(SYSTEM, prompt)
            drafts = _load_json(raw)
        except ProviderError:
            raise
        except ValueError:
            drafts, problems = {}, ["unreadable reply"]
            continue
        problems = problems_in(drafts)
        if not problems:
            break
        prompt = build_prompt(job, experience) + "\n\nYour last reply broke these rules, fix them:\n- " + "\n- ".join(problems)
    return drafts, problems, provider


def format_drafts(job, drafts: dict, problems: list[str]) -> list[str]:
    """Telegram messages, one per person, so each is easy to copy."""
    messages = [f"✉️ Drafts for #{job['num']} {job['title']} at {job['company']}\nFind each person on LinkedIn / the company site yourself."]
    for key, label in PEOPLE:
        item = drafts.get(key) or {}
        invite = item.get("invite", "")
        messages.append(
            f"👤 {label}\n\nLinkedIn invite ({len(invite)}/{INVITE_LIMIT}):\n{invite}\n\nMessage:\n{item.get('message', '')}"
        )
    if problems:
        messages.append("⚠️ Check before sending:\n- " + "\n- ".join(problems))
    return messages


def to_json(drafts: dict) -> str:
    return json.dumps(drafts, ensure_ascii=False)
