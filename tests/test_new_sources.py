"""Sources added 14 Dec 2026: RemoteJobs.org, SmartRecruiters, Breezy, Recruitee, Workday, Amazon + discover."""

from datetime import datetime, timezone

from jobagent import discover
from jobagent.models import Job
from jobagent.sources import ats, feeds

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


def test_remotejobs():
    data = {"data": [{"id": 9, "title": "Project Coordinator", "url": "https://remotejobs.org/j/9",
                      "apply_url": "https://remotejobs.org/j/9/apply", "company": {"name": "Acme"},
                      "location": "APAC", "posted_at": "2026-12-13T10:00:00Z", "description": "<p>Run projects</p>",
                      "salary_min": 12000, "salary_max": 15000, "salary_currency": "usd", "salary_period": "year"}],
            "pagination": {"has_more": False}}
    job = feeds.parse_remotejobs(data)[0]
    assert job.source == "remotejobs" and job.company == "Acme" and job.is_remote
    assert "India eligible" in job.location_text and job.description == "Run projects"
    assert job.salary_currency == "USD" and job.posted_at.day == 13


def test_smartrecruiters():
    data = {"content": [{"id": "7", "name": "Onboarding Specialist", "releasedDate": "2026-12-12T00:00:00Z",
                         "company": {"name": "Visa"}, "location": {"city": "Bengaluru", "country": "in", "remote": True},
                         "typeOfEmployment": {"label": "Full-time"}},
                        {"id": "8", "name": "Analyst", "location": {"city": "Pune", "country": "in", "hybrid": True}}]}
    jobs = ats.parse_smartrecruiters(data, "Visa", "Visa")
    assert jobs[0].url == "https://jobs.smartrecruiters.com/Visa/7" and jobs[0].is_remote is True
    assert "Remote" in jobs[0].location_text and jobs[1].is_remote is False


def test_breezy():
    data = [{"id": "a1", "name": "Onboarding Specialist - APAC", "url": "https://x.breezy.hr/p/a1",
             "published_date": "2026-12-10T00:00:00Z", "type": {"name": "Full-Time"},
             "location": {"country": {"name": "India"}, "city": "Remote", "is_remote": True, "name": "India"}}]
    job = ats.parse_breezy(data, "Multiplier", "usemultiplier")[0]
    assert job.source == "breezy:usemultiplier" and job.is_remote and "India" in job.location_text


def test_recruitee():
    data = {"offers": [{"id": 1, "title": "Ops Associate", "careers_url": "https://x.recruitee.com/o/ops",
                        "location": "India", "remote": True, "published_at": "2026-12-11 10:00:00 UTC",
                        "description": "<b>Ops</b>"},
                       {"id": 2, "title": "Office Manager", "careers_url": "u", "location": "Berlin", "on_site": True}]}
    jobs = ats.parse_recruitee(data, "Acme", "acme")
    assert jobs[0].is_remote is True and jobs[0].description == "Ops" and jobs[1].is_remote is False


def test_workday():
    data = {"jobPostings": [
        {"title": "Program Coordinator", "externalPath": "/job/India-Remote/Program-Coordinator_JR1",
         "locationsText": "India, Remote", "postedOn": "Posted 3 Days Ago", "remoteType": "Fully Remote",
         "bulletFields": ["JR1"]},
        {"title": "Analyst", "externalPath": "/job/Pune/Analyst_JR2", "locationsText": "Pune",
         "postedOn": "Posted 30+ Days Ago", "remoteType": "Hybrid", "bulletFields": ["JR2"]}]}
    jobs = ats.parse_workday(data, "NVIDIA", "nvidia.wd5/NVIDIAExternalCareerSite")
    assert jobs[0].url == "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/India-Remote/Program-Coordinator_JR1"
    assert jobs[0].is_remote is True and jobs[0].source == "workday:nvidia" and jobs[0].source_id == "JR1"
    assert jobs[1].is_remote is False
    assert (datetime.now(timezone.utc) - jobs[1].posted_at).days >= 30


def test_amazon():
    data = {"jobs": [{"title": "Virtual Customer Service Associate", "job_path": "/en/jobs/123/vcsa",
                      "normalized_location": "Hyderabad, Telangana, IND", "posted_date": "December 10, 2026",
                      "id_icims": "123", "description": "Help customers"}]}
    job = ats.parse_amazon(data, "Amazon", "IND")[0]
    assert job.url == "https://www.amazon.jobs/en/jobs/123/vcsa" and job.is_remote is True
    assert job.posted_at.day == 10


def test_open_to_india_is_strict():
    f = discover.open_to_india
    assert f("Remote - India") and f("Bengaluru, Karnataka, India") and f("APAC") and f("Worldwide")
    assert f("Remote", "Automation Engineer - Worldwide Remote")
    assert not f("USA - Remote") and not f("US Remote") and not f("Remote")
    assert not f("Germany, Tokyo, Spain, Korea, United States") and not f("Los Angeles, CA, Salt Lake City, UT")
    assert not f("San Francisco, CA", "Global Head of Workplace")
    assert not f("Remote | Europe", "Sr Security Engineer | Remote | Europe")
    assert not f("Worldwide, usa preferred") and f("Worldwide (Remote)")


def test_india_open_detection():
    jobs = [Job(source="x", source_id=str(i), company="c", title=t, url="u", location_text=l) for i, (t, l) in
            enumerate([("PM", "Remote - India"), ("PM", "Remote - US"), ("PM", "Worldwide"), ("PM", "Berlin")])]
    assert [j.location_text for j in discover.india_jobs(jobs)] == ["Remote - India", "Worldwide"]


def test_slugs():
    assert discover.slugs_for("Grafana Labs")[:2] == ["grafanalabs", "grafana-labs"]
    assert discover.slugs_for("Deel") == ["deel", "Deel"]


def test_find_board_picks_india_board(monkeypatch):
    def fake(ats_type):
        def fetch(company, slug):
            if ats_type == "ashby" and slug == "deel":
                return [Job(source="a", source_id="1", company="Deel", title="Ops", url="u", location_text="India")]
            raise RuntimeError("HTTP 404")
        return fetch
    monkeypatch.setattr(ats, "FETCHERS", {a: fake(a) for a in discover.GUESSABLE})
    result = discover.find_board("Deel", pause=0)
    assert (result.ats, result.slug, result.india) == ("ashby", "deel", 1)


def test_append_targets(tmp_path):
    path = tmp_path / "targets.yaml"
    path.write_text("companies:\n  - name: GitLab\n    ats: greenhouse\n    slug: gitlab\n\n# Removed 9 Dec: x\n",
                    encoding="utf-8")
    added = discover.append_targets([discover.BoardResult("Hugging Face", "workable", "huggingface", 5, 2, note="AI")], path)
    again = discover.append_targets([discover.BoardResult("Hugging Face", "workable", "huggingface", 5, 2, note="AI")], path)
    import yaml
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert added == 1 and again == 0
    assert data["companies"][-1] == {"name": "Hugging Face", "ats": "workable", "slug": "huggingface"}


def test_ats_from_text():
    f = discover.ats_from_text
    assert f("https://boards.greenhouse.io/gitlab") == ("greenhouse", "gitlab")
    assert f('<iframe src="https://boards.greenhouse.io/embed/job_board?for=acme">') == ("greenhouse", "acme")
    assert f("https://jobs.lever.co/sprinto/abc") == ("lever", "sprinto")
    assert f("https://jobs.ashbyhq.com/posthog") == ("ashby", "posthog")
    assert f("https://apply.workable.com/huggingface/") == ("workable", "huggingface")
    assert f("https://careers.smartrecruiters.com/Visa1") == ("smartrecruiters", "Visa1")
    assert f("https://acme.recruitee.com/") == ("recruitee", "acme")
    assert f("https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/x") == \
        ("workday", "nvidia.wd5/NVIDIAExternalCareerSite")
    assert f("https://example.com/careers") is None


def _zip(files):
    import io, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(f"remote-jobs-main/src/companies/{name}.md", text)
    return buf.getvalue()


def test_load_remoteintech_keeps_worldwide_remote_and_drops_canadian():
    files = {
        "a": "---\ntitle: \"Acme\"\nwebsite: https://acme.io\ncareers_url: https://jobs.lever.co/acme\n"
             "region: worldwide\nremote_policy: fully-remote\n---\nbody",
        "b": "---\ntitle: Eurocorp\nwebsite: https://e.eu\nregion: europe\nremote_policy: fully-remote\n---\n",
        "c": "---\ntitle: Maple\nwebsite: https://maple.ca\nregion: worldwide\nremote_policy: remote-first\n---\n",
        "d": "---\ntitle: Hyb\nwebsite: https://h.io\nregion: asia-pacific\nremote_policy: hybrid\n---\n",
        "e": "---\ntitle: Apac\nwebsite: https://ap.io\nregion: asia-pacific\nremote_policy: remote-first\n---\n",
    }
    got = discover.load_remoteintech(fetch=lambda url: _zip(files))
    assert sorted(c["name"] for c in got) == ["Acme", "Apac"]


def test_run_big_uses_careers_link_saves_and_respects_deadline(tmp_path, monkeypatch):
    from datetime import datetime, timedelta
    monkeypatch.setattr(discover, "RESULTS_FILE", tmp_path / "res.csv")
    monkeypatch.setattr(discover, "load_remoteintech", lambda: [
        {"name": "Acme", "careers_url": "https://jobs.lever.co/acme", "group": "RIT"}])
    monkeypatch.setattr(discover, "load_yaml", lambda path: {})
    calls = []

    def fake_test(company, ats_type, slug):
        calls.append((company, ats_type, slug))
        return discover.BoardResult(company, ats_type, slug, total=3, india=1)
    monkeypatch.setattr(discover, "test_board", fake_test)
    results = discover.run_big(["remoteintech"], workers=2)
    assert calls == [("Acme", "lever", "acme")] and results[0].india == 1
    assert "Acme" in (tmp_path / "res.csv").read_text(encoding="utf-8")
    # second run skips what was tested in the last 14 days
    assert discover.run_big(["remoteintech"], workers=2) == []
    # a deadline in the past starts nothing
    assert discover.run_big(["remoteintech"], retest=True, stop_at=datetime.now() - timedelta(minutes=1)) == []
