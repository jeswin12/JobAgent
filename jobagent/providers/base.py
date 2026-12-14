"""The interface every AI provider follows."""

from __future__ import annotations


class ProviderError(Exception):
    """The provider could not answer (bad key, network, server error...)."""


class QuotaExceeded(ProviderError):
    """The provider's rate or daily limit was hit."""


class Provider:
    name = "base"

    def complete_json(self, system: str, prompt: str) -> str:
        """Send one request and return the model's reply, which should be a JSON string."""
        raise NotImplementedError
