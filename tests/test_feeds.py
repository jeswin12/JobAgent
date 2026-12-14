"""New sources (Dec 2026): We Work Remotely, Real Work From Anywhere, Jobicy, Jobgether, plus /check."""

import json
from pathlib import Path

import pytest

from jobagent import manual
from jobagent.config import CONFIG_DIR, Settings, load_yaml
from jobagent.db import Database
from jobagent.providers import AIRouter
from jobagent.sources import BOARD_FETCHERS, feeds
from tests.test_ai import FakeProvider, reply_for

FIXTURES = Path(__file__).parent / "fixtures"


def text(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_remoteok_removed_and_new_sources_registered():
    assert "remoteok" not in BOARD_FETCHERS
    for name in ("weworkremotely", "jobicy", "realworkfromanywhere", "jobgether"):
        assert name in BOARD_FETCHERS


def test_wwr():
    jobs = feeds.parse_wwr(text("wwr.xml"))
    assert len(jobs) == 2
    assert jobs[0].company == "CommonLit" and jobs[0].title == "Production Coordinator"
    assert jobs[0].location_text == "USA Only"
    assert jobs[1].location_text == "Anywhere in the World"
    assert jobs[0].posted_at.day == 7 and jobs[0].description == "Review workbook files before print."


def test_rwfa():
    job = feeds.parse_rwfa(text("rwfa.xml"))[0]
    assert job.company == "Globex Ltd" and job.title == "Operations Coordinator"
    assert job.location_text == "Anywhere" and job.posted_at.year == 2026


def test_jobicy():
    job = feeds.parse_jobicy(json.loads(text("jobicy.json")))[0]
    assert job.title == "Project Coordinator & PMO"
    assert job.location_text == "APAC"
    assert job.salary_currency == "USD" and job.salary_max == 30000 and job.salary_period == "year"
    assert job.apply_url.startswith("https://jobicy.com/")     # free API: keep Jobicy links


def test_jobgether_has_no_description_but_says_so():
    job = feeds.parse_jobgether(json.loads(text("jobgether.json")))[0]
    assert job.company == "Hooli" and job.location_text == "Anywhere"
    assert job.salary_text == "60000-80000 EUR"
    assert "not available" in job.description


# ---------- /check ----------
@pytest.fixture
def env(tmp_path):
    settings = Settings(criteria=load_yaml(CONFIG_DIR / "criteria.yaml"), experience="CAPM",
                        gemini_min_gap_seconds=0, llm_fallback="")
    db = Database(tmp_path / "t.db")
    return settings, db, AIRouter(settings, db)


JD = ("Implementation Specialist (Remote, India)\n" + "Help new customers set up our product. " * 20
      + "\n1-2 years of experience. Open to candidates anywhere in India.")


def test_check_pasted_text_scores(env):
    settings, db, router = env
    job_id = "manual:" + manual._hash(JD)
    router._providers = {"gemini": FakeProvider("gemini", [reply_for([job_id], score=81)])}
    row, result = manual.check(JD, settings, db, router)
    assert result.status != "reject" and row["score"] == 81 and row["num"] == 1


def test_check_rejects_rule_breaker_without_ai(env):
    settings, db, router = env
    gemini = FakeProvider("gemini", [])
    router._providers = {"gemini": gemini}
    bad = JD + "\nYou must be authorized to work in the United States."
    row, result = manual.check(bad, settings, db, router)
    assert result.status == "reject" and gemini.calls == 0


def test_check_short_text_refused(env):
    settings, db, router = env
    with pytest.raises(manual.CannotRead):
        manual.check("Ops role", settings, db, router)


def test_check_unreadable_page(env, monkeypatch):
    settings, db, router = env
    monkeypatch.setattr(manual, "get_text", lambda url, retries=1: "<html><title>Wellfound</title><body>Log in</body></html>")
    with pytest.raises(manual.CannotRead, match="Paste the job text"):
        manual.check("https://wellfound.com/jobs/123", settings, db, router)


def test_bare_ampersand_in_feed_is_tolerated():
    xml = text("rwfa.xml").replace("Coordinate operations.", "R&D and ops & support")
    assert feeds.parse_rwfa(xml)[0].title == "Operations Coordinator"
