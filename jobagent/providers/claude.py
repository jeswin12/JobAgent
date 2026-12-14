"""Anthropic Claude API. Optional and off by default (it costs money per call)."""

from __future__ import annotations

from jobagent.providers.base import Provider, ProviderError, QuotaExceeded


class ClaudeProvider(Provider):
    name = "claude"

    def __init__(self, api_key: str, model: str):
        if not api_key:
            raise ProviderError("ANTHROPIC_API_KEY is empty in .env")
        import anthropic

        self._anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def complete_json(self, system: str, prompt: str) -> str:
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=4000,
                temperature=0.2,
                system=system + "\nReply with JSON only, no other text.",
                messages=[{"role": "user", "content": prompt}],
            )
        except self._anthropic.RateLimitError as error:
            raise QuotaExceeded(f"claude: {error}") from error
        except self._anthropic.APIError as error:
            raise ProviderError(f"claude: {error}") from error
        return "".join(block.text for block in response.content if getattr(block, "type", "") == "text")
