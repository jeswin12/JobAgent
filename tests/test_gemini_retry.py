"""Gemini retries busy-server errors (503) but not quota errors (429)."""

import pytest
from google.genai import errors

from jobagent.providers import gemini
from jobagent.providers.base import ProviderError, QuotaExceeded


class FakeModels:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def generate_content(self, **kwargs):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return type("R", (), {"text": outcome})()


def provider_with(outcomes, monkeypatch):
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    p = gemini.GeminiProvider("fake-key", "m")
    p.client = type("C", (), {"models": FakeModels(outcomes)})()
    return p


def busy():
    return errors.ServerError(503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}})


def test_retries_503_then_succeeds(monkeypatch):
    p = provider_with([busy(), busy(), '{"ok": true}'], monkeypatch)
    assert p.complete_json("s", "p") == '{"ok": true}' and p.client.models.calls == 3


def test_gives_up_after_three_503s(monkeypatch):
    p = provider_with([busy(), busy(), busy()], monkeypatch)
    with pytest.raises(ProviderError):
        p.complete_json("s", "p")


def test_quota_not_retried(monkeypatch):
    quota = errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    p = provider_with([quota], monkeypatch)
    with pytest.raises(QuotaExceeded):
        p.complete_json("s", "p")
    assert p.client.models.calls == 1
