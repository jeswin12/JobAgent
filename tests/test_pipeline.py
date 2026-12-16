"""A whole scan with fake sources and a fake AI: nothing touches the internet."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from jobagent import pipeline
from jobagent.bot import split_message
from jobagent.config import CONFIG_DIR, Settings, load_yaml
from jobagent.db import Database
from jobagent.export import export_tracker
from jobagent.logging_setup import redact
from jobagent.models import Job
from jobagent.providers import AIRouter
from tests.test_ai import FakeProvider, reply_for

NOW = datetime.now(timezone.utc)


def fake_jobs(_targets):
    good = Job(source="himalayas", source_id="g", company="Acme", title="Implementation Specialist",
               url="https://x/g", location_text="India", posted_at=NOW - timedelta(days=1), is_remote=True)
    bad = Job(source="remotive", source_id="b", company="Initech", title="Senior Software Engineer",
              url="https://x/b", location_text="USA", posted_at=NOW - timedelta(days=1))
    gone = Job(source="remoteok", source_id="z", company="Gone Inc", title="Project Assistant",
               url="https://x/z", location_text="Worldwide", posted_at=NOW - timedelta(days=1))
    return [good, bad, gone], {"workingnomads": "timeout"}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "fetch_all", fake_jobs)
    from jobagent.employer import Verdict
    monkeypatch.setattr(pipeline, "verify_job", lambda job, days: Verdict(live=job.url != "https://x/z", verified=True))
    monkeypatch.setattr(pipeline.time, "sleep", lambda s: None)
    settings = Settings(criteria=load_yaml(CONFIG_DIR / "criteria.yaml"), experience="CAPM", gemini_min_gap_seconds=0,
                        llm_fallback="")
    db = Database(tmp_path / "t.db")
    router = AIRouter(settings, db)
    router._providers = {"gemini": FakeProvider("gemini", [reply_for(["himalayas:g"], score=85)])}
    return settings, db, router


def test_full_scan(setup, tmp_path):
    settings, db, router = setup
    report = pipeline.run_scan(settings, db, router)
    assert report["fetched"] == 3 and report["new"] == 3
    assert report["rejected"] == 1 and report["gone"] == 1 and report["scored"] == 1
    assert report["errors"] == {"workingnomads": "timeout"}

    matches = db.unnotified_matches(70)
    assert [m["id"] for m in matches] == ["himalayas:g"]

    # A second scan sees nothing new and spends no AI calls.
    again = pipeline.run_scan(settings, db, router)
    assert again["new"] == 0 and again["scored"] == 0

    path = export_tracker(db, tmp_path)
    assert path.exists() and path.suffix == ".xlsx"


def test_report_text(setup):
    settings, db, router = setup
    text = pipeline.format_report(pipeline.run_scan(settings, db, router))
    assert "fetched 3" in text and "workingnomads" in text


def test_split_message_keeps_everything():
    text = "\n".join(f"line {i} " + "x" * 90 for i in range(200))
    chunks = split_message(text, 1000)
    assert all(len(c) <= 1000 for c in chunks)
    assert "\n".join(chunks) == text


def test_secrets_redacted():
    assert redact("token 123:ABC failed", ["123:ABC"]) == "token *** failed"


def test_recheck_saves_verdict_when_source_has_a_colon(setup, monkeypatch):
    """Company-board ids look like 'lever:acme:123'; recheck must rebuild the same id or nothing is saved."""
    from jobagent.employer import Verdict
    from jobagent.models import FilterResult
    settings, db, _ = setup
    job = Job(source="lever:acme", source_id="123", company="Acme", title="Project Coordinator",
              url="https://jobs.lever.co/acme/123", location_text="Remote", posted_at=NOW - timedelta(days=1))
    db.insert_job(job, FilterResult())
    seen = []
    monkeypatch.setattr(pipeline, "verify_job", lambda j, days: seen.append(j.id) or Verdict(live=False))
    report = pipeline.recheck(settings, db)
    assert seen == ["lever:acme:123"]
    assert report["gone"] == 1 and len(report["dropped"]) == 1 and "posting gone" in report["dropped"][0]
