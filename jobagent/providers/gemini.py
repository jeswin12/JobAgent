"""Google Gemini (free tier). Main brain.

Free-tier note: Google may use free-tier prompts to improve its products,
so we only send job posts and config/experience.md, never personal details.
"""

from __future__ import annotations

import time

from jobagent.providers.base import Provider, ProviderError, QuotaExceeded


class GeminiProvider(Provider):
    name = "gemini"

    def __init__(self, api_key: str, model: str):
        if not api_key:
            raise ProviderError("GEMINI_API_KEY is empty in .env")
        from google import genai           # imported here so other providers work without it
        from google.genai import types

        self._types = types
        self.client = genai.Client(api_key=api_key)
        self.model = model

    def complete_json(self, system: str, prompt: str) -> str:
        from google.genai import errors

        config = self._types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            temperature=0.2,
        )
        # 500/503 "high demand" errors are usually over within a minute: wait and retry before giving up.
        waits = [15, 45]
        for attempt in range(len(waits) + 1):
            try:
                response = self.client.models.generate_content(model=self.model, contents=prompt, config=config)
                break
            except errors.APIError as error:
                code = getattr(error, "code", None)
                if code == 429:
                    raise QuotaExceeded(f"gemini: rate/quota limit ({error.message})") from error
                if code in (500, 503) and attempt < len(waits):
                    time.sleep(waits[attempt])
                    continue
                raise ProviderError(f"gemini: {code} {getattr(error, 'message', error)}") from error
        text = response.text or ""
        if not text.strip():
            raise ProviderError("gemini: empty reply")
        return text
