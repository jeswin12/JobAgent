"""AI providers behind one small interface, plus a router that handles quota and fallback.

Switch the main brain with LLM_PROVIDER in .env (gemini | ollama | claude).
If it fails or runs out of quota, LLM_FALLBACK is tried for the rest of that call.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from jobagent.config import Settings
from jobagent.db import Database
from jobagent.providers.base import Provider, ProviderError, QuotaExceeded

log = logging.getLogger(__name__)

# Gemini's daily quota resets at midnight Pacific time.
_QUOTA_ZONE = ZoneInfo("America/Los_Angeles")


def build_provider(name: str, settings: Settings) -> Provider:
    if name == "gemini":
        from jobagent.providers.gemini import GeminiProvider
        return GeminiProvider(settings.gemini_api_key, settings.gemini_model)
    if name == "ollama":
        from jobagent.providers.ollama_provider import OllamaProvider
        return OllamaProvider(settings.ollama_model, settings.ollama_host)
    if name == "claude":
        from jobagent.providers.claude import ClaudeProvider
        return ClaudeProvider(settings.anthropic_api_key, settings.claude_model)
    raise ProviderError(f"unknown provider '{name}' (use gemini, ollama or claude)")


class AIRouter:
    """Sends a request to the main provider, falling back when it fails."""

    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db
        self.chain = [p for p in (settings.llm_provider, settings.llm_fallback) if p]
        self._providers: dict[str, Provider] = {}
        self._last_call: dict[str, float] = {}
        self.events: list[str] = []          # human-readable notes for Telegram (fallbacks, quota)

    def quota_day(self) -> str:
        return datetime.now(_QUOTA_ZONE).date().isoformat()

    def limit_for(self, name: str) -> int | None:
        return self.settings.gemini_daily_limit if name == "gemini" else None

    def remaining(self, name: str) -> int | None:
        limit = self.limit_for(name)
        if limit is None:
            return None
        return max(0, limit - self.db.calls_today(name, self.quota_day()))

    def complete_json(self, system: str, prompt: str) -> tuple[str, str]:
        """Return (raw_text, provider_name). Raises ProviderError if every provider fails."""
        errors = []
        for name in self.chain:
            try:
                provider = self._get(name)
                remaining = self.remaining(name)
                if remaining is not None and remaining <= 0:
                    raise QuotaExceeded(f"{name}: daily limit of {self.limit_for(name)} calls reached")
                self._respect_gap(name)
                text = provider.complete_json(system, prompt)
                self.db.add_call(name, self.quota_day())
                return text, name
            except QuotaExceeded as error:
                self._note(f"{name} quota used up; switching to fallback" if name != self.chain[-1] else str(error))
                errors.append(str(error))
            except Exception as error:  # noqa: BLE001
                self._note(f"{name} failed ({type(error).__name__}); trying fallback" if name != self.chain[-1]
                           else f"{name} failed ({type(error).__name__})")
                log.warning("%s failed: %s", name, error)
                errors.append(f"{name}: {error}")
        raise ProviderError("; ".join(errors) or "no AI provider configured")

    def _get(self, name: str) -> Provider:
        if name not in self._providers:
            self._providers[name] = build_provider(name, self.settings)
        return self._providers[name]

    def _respect_gap(self, name: str) -> None:
        if name != "gemini":
            return
        gap = self.settings.gemini_min_gap_seconds
        wait = self._last_call.get(name, 0) + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_call[name] = time.monotonic()

    def _note(self, message: str) -> None:
        if message not in self.events:
            self.events.append(message)
        log.info(message)
