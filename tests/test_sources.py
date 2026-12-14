"""Each source parser turns a saved sample response into Job objects with the right fields."""

import json
from pathlib import Path

from jobagent.sources import ats, boards, dedupe

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_himalayas():
    jobs = boards.parse_himalayas(load("himalayas.json"))
    assert len(jobs) == 2
    job = jobs[0]
    assert job.title == "Implementation Specialist"
    assert job.company == "Acme SaaS"
    assert job.location_text == "India, Philippines"
    assert job.salary_currency == "USD" and job.salary_max == 24000
    assert job.apply_url.startswith("https://himalayas.app/")   # Himalayas terms: apply via applicationLink
    assert job.posted_at is not None
    assert "Onboard new customers" in job.description and "<p>" not in job.description
    assert jobs[1].location_text == "Worldwide"                 # no restrictions = worldwide


def test_remotive():
    job = boards.parse_remotive(load("remotive.json"))[0]
    assert job.source_id == "101"
    assert job.location_text == "Worldwide"
    assert job.salary_text == "$30k - $40k"
    assert job.posted_at is not None


def test_remoteok_skips_legal_notice():
    jobs = boards.parse_remoteok(load("remoteok.json"))
    assert len(jobs) == 1
    assert jobs[0].title == "Customer Support Agent"
    assert jobs[0].salary_max is None                           # 0 means "not stated"


def test_workingnomads():
    job = boards.parse_workingnomads(load("workingnomads.json"))[0]
    assert job.source_id == "1750002"
    assert "APAC" in job.location_text
    assert job.posted_at.year == 2026


def test_greenhouse_double_escaped_html():
    job = ats.parse_greenhouse(load("greenhouse.json"), "GitLab", "gitlab")[0]
    assert job.source == "greenhouse:gitlab"
    assert job.description == "Gather requirements"
    assert job.is_remote is True


def test_lever():
    job = ats.parse_lever(load("lever.json"), "PeopleGrove", "peoplegrove")[0]
    assert job.is_remote is True
    assert job.salary_currency == "INR" and job.salary_min == 900000
    assert job.salary_period == "year"
    assert job.posted_at is not None                            # createdAt is in milliseconds


def test_ashby():
    job = ats.parse_ashby(load("ashby.json"), "Co", "co")[0]
    assert job.location_text == "Remote, India"
    assert job.is_remote is True


def test_workable():
    job = ats.parse_workable(load("workable.json"), "Quantum", "quantum")[0]
    assert job.company == "Quantum"
    assert job.location_text == "India"
    assert job.is_remote is True


def test_dedupe_prefers_company_board():
    board = boards.parse_himalayas(load("himalayas.json"))[0]
    company = ats.parse_greenhouse(load("greenhouse.json"), "Acme SaaS", "acme")[0]
    company.title = "Implementation Specialist"
    kept = dedupe([board, company])
    assert len(kept) == 1 and kept[0].source == "greenhouse:acme"
