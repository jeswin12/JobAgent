"""Ollama: a small model running on the laptop itself. Offline fallback.

Slow on CPU (no useful GPU on this laptop) but free and private.
Install Ollama, then:  ollama pull llama3.2:3b
"""

from __future__ import annotations

from jobagent.providers.base import Provider, ProviderError


class OllamaProvider(Provider):
    name = "ollama"

    def __init__(self, model: str, host: str):
        import ollama

        self.client = ollama.Client(host=host, timeout=600)
        self.model = model

    def complete_json(self, system: str, prompt: str) -> str:
        try:
            response = self.client.chat(
                model=self.model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                format="json",
                options={"temperature": 0.2, "num_ctx": 8192},
            )
        except Exception as error:  # noqa: BLE001 - connection refused, model missing, etc.
            raise ProviderError(f"ollama: {error} (is Ollama running and the model pulled?)") from error
        text = response.message.content or ""
        if not text.strip():
            raise ProviderError("ollama: empty reply")
        return text
