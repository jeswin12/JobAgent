"""AI scoring, drafts, quota and fallback, using fake providers (no real API calls, no keys)."""

import json
from pathlib import Path

import pytest

from jobagent import providers
from jobagent.config import CONFIG_DIR, Settings, load_yaml
from jobagent.db import Database
from jobagent.drafts import make_drafts, problems_in
from jobagent.models import FilterResult, Job
from jobagent.providers import AIRouter
from jobagent.providers.base import Provider, ProviderError, QuotaExceeded
from jobagent.scoring import parse_scores, score_jobs

CRITERIA = load_yaml(CONFIG_DIR / "criteria.yaml")


class FakeProvider(Provider):
    def __init__(self, name, replies):
        self.name = name
        self.replies = list(replies)
        self.calls = 0

    def complete_json(self, system, prompt):
        self.calls += 1
        reply = self.replies.pop(0) if self.replies else self.replies_default
        if isinstance(reply, Exception):
            raise reply
        return reply

    replies_default = "{}"


@pytest.fixture
def db(tmp_path: Path):
    return Database(tmp_path / "test.db")


def router_with(db, fakes: dict, primary="gemini", fallback="ollama", limit=15):
    settings = Settings(llm_provider=primary, llm_fallback=fallback, gemini_daily_limit=limit,
                        gemini_min_gap_seconds=0, criteria=CRITERIA, experience="Profile: CAPM.")
    router = AIRouter(settings, db)
    router._providers = fakes
    return router


def add_jobs(db, count):
    for i in range(count):
        job = Job(source="test", source_id=str(i), company=f"Co{i}", title="Implementation Specialist", url=f"https://x/{i}")
        db.insert_job(job, FilterResult())
    return db.jobs_to_score(50)


def reply_for(ids, score=75):
    return json.dumps({"results": [{"job_id": i, "score": score, "role_family": "A", "summary": "s",
                                    "fit_reasons": ["a"], "gaps": [], "red_flags": []} for i in ids]})


def test_parse_scores_validates():
    raw = json.dumps({"results": [
        {"job_id": "test:1", "score": 88, "role_family": "b"},
        {"job_id": "test:2", "score": 150},                 # out of range -> dropped
        {"job_id": "other:9", "score": 50},                 # not asked for -> dropped
    ]})
    scores = parse_scores(raw, ["test:1", "test:2"])
    assert list(scores) == ["test:1"] and scores["test:1"].role_family == "B"


def test_parse_scores_accepts_code_fence():
    assert parse_scores("```json\n" + reply_for(["a"]) + "\n```", ["a"])["a"].score == 75


def test_batching_uses_few_calls(db):
    rows = add_jobs(db, 12)                                  # batch_size 6 -> 2 calls
    ids = [r["id"] for r in rows]
    gemini = FakeProvider("gemini", [reply_for(ids[:6]), reply_for(ids[6:])])
    scored, problems = score_jobs(rows, router_with(db, {"gemini": gemini}), "p", CRITERIA)
    assert scored == 12 and gemini.calls == 2 and not problems
    assert db.jobs_to_score(50) == []                        # never scored twice


def test_missing_results_retried_once(db):
    rows = add_jobs(db, 2)
    ids = [r["id"] for r in rows]
    gemini = FakeProvider("gemini", [reply_for(ids[:1]), reply_for(ids[1:])])
    scored, _ = score_jobs(rows, router_with(db, {"gemini": gemini}), "p", CRITERIA)
    assert scored == 2 and gemini.calls == 2


def test_garbage_twice_marks_failed_not_guessed(db):
    rows = add_jobs(db, 1)
    gemini = FakeProvider("gemini", ["not json", "still not json"])
    scored, problems = score_jobs(rows, router_with(db, {"gemini": gemini}), "p", CRITERIA)
    assert scored == 0 and problems
    assert db.counts()["scored"] == 0


def test_fallback_on_quota(db):
    rows = add_jobs(db, 1)
    gemini = FakeProvider("gemini", [QuotaExceeded("429")])
    ollama = FakeProvider("ollama", [reply_for([rows[0]["id"]])])
    router = router_with(db, {"gemini": gemini, "ollama": ollama})
    scored, _ = score_jobs(rows, router, "p", CRITERIA)
    assert scored == 1 and ollama.calls == 1
    assert any("gemini" in e for e in router.events)


def test_daily_limit_stops_before_calling(db):
    rows = add_jobs(db, 1)
    gemini = FakeProvider("gemini", [reply_for([rows[0]["id"]])])
    router = router_with(db, {"gemini": gemini}, fallback="", limit=0)
    scored, problems = score_jobs(rows, router, "p", CRITERIA)
    assert gemini.calls == 0 and scored == 0 and problems


def test_all_providers_down_raises(db):
    router = router_with(db, {"gemini": FakeProvider("gemini", [ProviderError("down")]),
                              "ollama": FakeProvider("ollama", [ProviderError("not running")])})
    with pytest.raises(ProviderError):
        router.complete_json("s", "p")


def test_quota_counter_counts(db):
    router = router_with(db, {"gemini": FakeProvider("gemini", ["{}", "{}"])}, limit=5)
    router.complete_json("s", "p")
    router.complete_json("s", "p")
    assert router.remaining("gemini") == 3


# ---------- drafts ----------
GOOD = {k: {"invite": "Hi, I applied for the Implementation Specialist role and would value connecting.",
            "message": "Hi, longer message."} for k in ("recruiter", "hiring_manager", "team_member")}


def test_good_drafts_have_no_problems():
    assert problems_in(GOOD) == []


def test_draft_problems_caught():
    bad = json.loads(json.dumps(GOOD))
    bad["recruiter"]["invite"] = "x" * 250
    bad["team_member"]["message"] = "Hi [Name], ..."
    problems = problems_in(bad)
    assert any("250 characters" in p for p in problems)
    assert any("placeholder" in p for p in problems)


def test_drafts_retry_until_rules_met(db):
    bad = json.loads(json.dumps(GOOD))
    bad["recruiter"]["invite"] = "x" * 250
    gemini = FakeProvider("gemini", [json.dumps(bad), json.dumps(GOOD)])
    row = add_jobs(db, 1)[0]
    drafts, problems, _ = make_drafts(row, router_with(db, {"gemini": gemini}), "p")
    assert problems == [] and gemini.calls == 2


def test_draft_rules_in_prompt():
    from jobagent import drafts
    for must in ("JUST APPLIED", "Jeswin Joy", "never \"managed\"", "Hair Nutri"):
        assert must in drafts.SYSTEM
