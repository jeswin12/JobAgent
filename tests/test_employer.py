"""Employer-page check: the ModMed bug (board said remote + fresh, employer said on-site + 30 days)."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from jobagent import employer
from jobagent.db import Database
from jobagent.models import FilterResult, Job

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
WD = "https://modmed.wd1.myworkdayjobs.com/en-US/ModMed/job/Hyderabad/Project-Coordinator_R1234"


def page(url, body="", status=200):
    return httpx.Response(status, text=body, request=httpx.Request("GET", url))


def board_job(**kw):
    base = dict(source="jobgether", source_id="1", company="ModMed", title="Project Coordinator",
                url="https://jobgether.com/offer/abc-project-coordinator",
                apply_url="https://jobgether.com/offer/abc-project-coordinator",
                location_text="India", posted_at=NOW - timedelta(days=1), is_remote=True)
    base.update(kw)
    return Job(**base)


@pytest.fixture
def web(monkeypatch):
    pages, apis = {}, {}

    def fake_get(url):
        if url in pages:
            return page(url, pages[url])
        return page(url, "", 404)

    def fake_json(url, params=None, retries=0):
        if url in apis:
            return apis[url]
        raise RuntimeError(f"{url}: HTTP 404")

    monkeypatch.setattr(employer, "head_or_get", fake_get)
    monkeypatch.setattr(employer, "get_json", fake_json)
    return pages, apis


def test_modmed_case_rejected_via_workday(web):
    pages, apis = web
    pages["https://jobgether.com/offer/abc-project-coordinator"] = f'<html><a href="{WD}">Apply</a>' + "x" * 400
    apis["https://modmed.wd1.myworkdayjobs.com/wday/cxs/modmed/ModMed/job/Hyderabad/Project-Coordinator_R1234"] = {
        "jobPostingInfo": {"title": "Project Coordinator", "location": "Hyderabad", "remoteType": "On-site",
                           "postedOn": "Posted 30+ Days Ago", "startDate": "2026-11-02"}}
    verdict = employer.verify_job(board_job(), 7, NOW)
    assert verdict.verified and verdict.employer_url == WD
    assert any("On-site" in r for r in verdict.rejects)
    assert any("38 days" in r for r in verdict.rejects)


def test_workday_posted_text_used_when_no_date(web):
    pages, apis = web
    pages["https://jobgether.com/offer/abc-project-coordinator"] = f'{{"applyUrl":"{WD}"}}'
    apis["https://modmed.wd1.myworkdayjobs.com/wday/cxs/modmed/ModMed/job/Hyderabad/Project-Coordinator_R1234"] = {
        "jobPostingInfo": {"location": "India Remote", "postedOn": "Posted 30+ Days Ago"}}
    verdict = employer.verify_job(board_job(), 7, NOW)
    assert any("30+ days" in r for r in verdict.rejects)
    assert not any("On-site" in r or "Hybrid" in r for r in verdict.rejects)


def test_json_ld_remote_and_fresh_passes(web):
    pages, _ = web
    url = "https://careers.acme.com/jobs/42"
    pages[url] = ('<script type="application/ld+json">{"@context":"https://schema.org","@type":"JobPosting",'
                  '"datePosted":"2026-12-08","jobLocationType":"TELECOMMUTE",'
                  '"applicantLocationRequirements":{"@type":"Country","name":"India"}}</script>')
    pages["https://himalayas.app/j/1"] = "ok"
    verdict = employer.verify_job(board_job(source="himalayas", company="Acme", url="https://himalayas.app/j/1",
                                            apply_url=url), 7, NOW)
    assert verdict.verified and not verdict.rejects and not verdict.flags


def test_json_ld_office_only_and_labelled_hybrid(web):
    pages, _ = web
    url = "https://careers.acme.com/jobs/43"
    pages["https://himalayas.app/j/2"] = "board"
    pages[url] = ('<script type="application/ld+json">[{"@type":"JobPosting","datePosted":"2026-12-09",'
                  '"jobLocation":{"@type":"Place","address":{"addressLocality":"Pune","addressCountry":"IN"}}}]</script>'
                  "<p>Workplace type: Hybrid</p>")
    verdict = employer.verify_job(board_job(source="himalayas", company="Acme", url="https://himalayas.app/j/2",
                                            apply_url=url), 7, NOW)
    assert any("Hybrid" in r for r in verdict.rejects)

    pages[url] = ('<script type="application/ld+json">{"@type":"JobPosting","datePosted":"2026-12-09",'
                  '"jobLocation":{"@type":"Place","address":{"addressLocality":"Pune","addressCountry":"IN"}}}</script>')
    verdict = employer.verify_job(board_job(source="himalayas", company="Acme", url="https://himalayas.app/j/2",
                                            apply_url=url), 7, NOW)
    assert not verdict.rejects and any("Pune" in f for f in verdict.flags)


def test_found_by_searching_company_lever(web):
    pages, apis = web
    pages["https://jobgether.com/offer/abc-project-coordinator"] = "no links here " * 50
    apis["https://api.lever.co/v0/postings/modmed"] = [
        {"text": "Project Coordinator", "hostedUrl": "https://jobs.lever.co/modmed/11111111-2222-3333-4444-555555555555"}]
    apis["https://api.lever.co/v0/postings/modmed/11111111-2222-3333-4444-555555555555"] = {
        "workplaceType": "hybrid", "createdAt": int((NOW - timedelta(days=2)).timestamp() * 1000)}
    verdict = employer.verify_job(board_job(), 7, NOW)
    assert verdict.verified and verdict.how == "lever api"
    assert any("Hybrid" in r for r in verdict.rejects)


def test_not_found_is_flagged_not_rejected(web):
    pages, _ = web
    pages["https://jobgether.com/offer/abc-project-coordinator"] = "nothing " * 100
    verdict = employer.verify_job(board_job(), 7, NOW)
    assert verdict.live is True and not verdict.verified and not verdict.rejects
    assert any("not verified" in f for f in verdict.flags)


def test_board_gone(web):
    verdict = employer.verify_job(board_job(), 7, NOW)     # board page 404
    assert verdict.live is False


def test_jobgether_partner_listing_rejected_hidden_employer(web):
    pages, _ = web
    job = board_job(source="lever:jobgether", company="Jobgether (partner companies)",
                    url="https://jobs.lever.co/jobgether/x", apply_url="https://jobs.lever.co/jobgether/x/apply")
    pages[job.url] = "page " * 100
    verdict = employer.verify_job(job, 7, NOW)
    assert any("hidden" in r for r in verdict.rejects) and not verdict.verified


def test_company_ats_job_trusted_but_text_checked(web):
    job = board_job(source="greenhouse:acme", company="Acme", url="https://boards.greenhouse.io/acme/jobs/1",
                    description="This is a hybrid role with 3 days a week in the office.")
    verdict = employer.verify_job(job, 7, NOW)
    assert verdict.verified and verdict.live and any("office work" in f for f in verdict.flags)


def test_save_verdict_updates_status_and_is_idempotent(tmp_path):
    db = Database(tmp_path / "t.db")
    job = board_job()
    db.insert_job(job, FilterResult())
    v = employer.Verdict(live=True, verified=True, employer_url=WD, rejects=["employer page says On-site"])
    db.save_verdict(job.id, v)
    db.save_verdict(job.id, v)
    row = db.get_job(1)
    assert row["filter_status"] == "reject" and row["verified"] == 1 and row["employer_url"] == WD
    assert row["filter_reasons"].count("On-site") == 1


def test_old_database_gets_new_columns(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE jobs (num INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE, title TEXT, company TEXT, filter_status TEXT, score INTEGER)")
    conn.execute("INSERT INTO jobs (id, title, company) VALUES ('a', 'Strategy &amp; Ops', 'X')")
    conn.commit(); conn.close()
    db = Database(path)
    with db.connect() as c:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(jobs)")}
        title = c.execute("SELECT title FROM jobs").fetchone()["title"]
    assert {"employer_url", "verified"} <= cols and title == "Strategy & Ops"


@pytest.mark.parametrize("text,days", [("Posted Today", 0), ("Posted Yesterday", 1), ("Posted 30+ Days Ago", 30),
                                       ("posted 3 days ago", 3), ("no date", None)])
def test_posted_days(text, days):
    assert employer._posted_days(text) == days


def test_found_on_smartrecruiters(web):
    pages, apis = web
    pages["https://jobgether.com/offer/abc-project-coordinator"] = "nothing " * 100
    apis["https://api.smartrecruiters.com/v1/companies/modmed/postings"] = {"content": [
        {"id": "7", "name": "Project Coordinator", "releasedDate": "2026-12-09T10:00:00Z",
         "location": {"city": "Hyderabad", "country": "in", "remote": False}}]}
    verdict = employer.verify_job(board_job(), 7, NOW)
    assert verdict.verified and not verdict.rejects and any("Hyderabad" in f for f in verdict.flags)


def test_board_page_date_beats_feed_date(web):
    """Himalayas' feed said 15 Dec for a job its own page dated 13 days earlier."""
    pages, _ = web
    job = board_job(source="himalayas", company="Talogy", title="Project Administrator",
                    url="https://himalayas.app/companies/talogy/jobs/project-administrator",
                    apply_url="https://himalayas.app/companies/talogy/jobs/project-administrator")
    old = (NOW - timedelta(days=13)).isoformat()
    pages[job.url] = ('<script type="application/ld+json">{"@type": "JobPosting", "title": "Project Administrator",'
                      f' "datePosted": "{old}"}}</script>' + "x" * 400)
    verdict = employer.verify_job(job, 10, NOW)
    assert any("job board page says posted 13 days ago" in r for r in verdict.rejects)


def test_board_page_recent_date_passes(web):
    pages, _ = web
    job = board_job(source="himalayas", url="https://himalayas.app/x", apply_url="https://himalayas.app/x")
    pages[job.url] = ('<script type="application/ld+json">{"@type": "JobPosting",'
                      f' "datePosted": "{(NOW - timedelta(days=3)).isoformat()}"}}</script>' + "x" * 400)
    verdict = employer.verify_job(job, 10, NOW)
    assert not any("job board page" in r for r in verdict.rejects)
