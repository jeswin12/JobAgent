"""Referral finder (/people): ranking, Hunter parsing, errors and caching. No real API calls."""

import httpx
import pytest

from jobagent import people
from jobagent.db import Database

HUNTER_REPLY = {
    "data": {
        "domain": "speedcast.com", "organization": "Speedcast", "pattern": "{first}.{last}",
        "emails": [
            {"value": "talent@speedcast.com", "type": "generic"},
            {"value": "asha.r@speedcast.com", "type": "personal", "first_name": "Asha", "last_name": "R",
             "position": "Talent Acquisition Partner", "department": "hr", "confidence": 95},
            {"value": "ravi.k@speedcast.com", "type": "personal", "first_name": "Ravi", "last_name": "K",
             "position": "Project Coordinator", "department": "operations", "confidence": 80,
             "verification": {"status": "valid"}, "linkedin": "ravik"},
            {"value": "meera.s@speedcast.com", "type": "personal", "first_name": "Meera", "last_name": "S",
             "position": "Senior Project Manager", "seniority": "senior", "confidence": 90},
            {"value": "x@speedcast.com", "type": "personal", "first_name": "", "last_name": ""},
            {"value": "joe@speedcast.com", "type": "personal", "first_name": "Joe", "last_name": "B",
             "position": "Software Engineer", "department": "it", "confidence": 99},
        ],
    }
}


def test_tiers():
    assert people.tier_for("Project Coordinator", "", "") == 1
    assert people.tier_for("PMO Analyst", "", "") == 1
    assert people.tier_for("Senior Project Manager", "", "") == 2
    assert people.tier_for("Director of Delivery", "", "") == 2
    assert people.tier_for("Talent Acquisition Partner", "", "") == 4
    assert people.tier_for("People Operations Lead", "", "") == 4
    assert people.tier_for("HR Generalist", "", "") == 4
    assert people.tier_for("Graphic Designer", "design", "") == 3
    assert people.tier_for("Chief Technology Officer", "", "executive") == 2


def test_parse_ranks_peers_first_hr_last_and_drops_generic_and_nameless():
    result = people.parse_hunter(HUNTER_REPLY, "Speedcast")
    names = [p.name for p in result.people]
    assert names[0] == "Ravi K"                      # does the work
    assert names[-1] == "Asha R"                     # recruiter last
    assert "talent@speedcast.com" not in [p.email for p in result.people]
    assert len(result.people) == 4
    assert result.people[0].linkedin == "https://www.linkedin.com/in/ravik"
    assert result.domain == "speedcast.com" and result.pattern == "{first}.{last}"


def test_unknown_company_gives_note():
    result = people.parse_hunter({"data": {"domain": None, "emails": []}}, "Nobody Ltd")
    assert result.people == [] and "/people N company.com" in result.note


class FakeClient:
    def __init__(self, status, body=None, **kwargs):
        self.status, self.body, self.kwargs = status, body or {}, kwargs
        FakeClient.last = self

    def __call__(self, *args, **kwargs):           # used as httpx.Client(...)
        self.kwargs = kwargs
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, params=None):
        self.params = params
        return httpx.Response(self.status, json=self.body, request=httpx.Request("GET", url))


@pytest.mark.parametrize("status,words", [(401, "rejected the API key"), (429, "used up"), (403, "rate limit")])
def test_hunter_errors_are_friendly(monkeypatch, status, words):
    monkeypatch.setattr(people.httpx, "Client", FakeClient(status))
    with pytest.raises(people.PeopleError, match=words):
        people.hunter_search("secret-key", "Speedcast")


def test_hunter_key_goes_in_header_not_url(monkeypatch):
    fake = FakeClient(200, HUNTER_REPLY)
    monkeypatch.setattr(people.httpx, "Client", fake)
    result = people.hunter_search("secret-key", "Speedcast")
    assert fake.kwargs["headers"]["X-API-KEY"] == "secret-key"
    assert "api_key" not in fake.params and fake.params["company"] == "Speedcast"
    assert fake.params["limit"] == 10 and result.people


def test_domain_overrides_company(monkeypatch):
    fake = FakeClient(200, HUNTER_REPLY)
    monkeypatch.setattr(people.httpx, "Client", fake)
    people.hunter_search("k", "Speedcast", "speedcast.com")
    assert fake.params.get("domain") == "speedcast.com" and "company" not in fake.params


def test_no_key():
    with pytest.raises(people.PeopleError, match="No HUNTER_API_KEY"):
        people.hunter_search("", "Speedcast")


def test_format_always_has_free_links_and_never_sends_anything():
    text = people.format_people(12, "Speedcast", "Project Administrator", None, error="No key")
    assert "linkedin.com/search" in text and "google.com/search" in text
    assert "You send them yourself" in text
    full = people.format_people(12, "Speedcast", "Project Administrator", people.parse_hunter(HUNTER_REPLY, "Speedcast"),
                                credits_left=24)
    assert full.index("Ravi K") < full.index("Asha R")
    assert "ravi.k@speedcast.com" in full and "24" in full


def test_people_cache(tmp_path):
    db = Database(tmp_path / "t.db")
    db.save_people("speedcast", {"company": "Speedcast", "people": []})
    assert db.get_people("speedcast", 30)["company"] == "Speedcast"
    assert db.get_people("other", 30) is None
