"""One shared, polite HTTP client for every job source."""

from __future__ import annotations

import time

import httpx

from jobagent import __version__

USER_AGENT = f"JobAgent/{__version__} (personal job search; github.com/jeswin12)"
TIMEOUT = httpx.Timeout(30.0, connect=10.0)


def get_json(url: str, params: dict | None = None, retries: int = 2):
    """GET a URL and return parsed JSON. Retries briefly on network errors and 429/5xx."""
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
                response = client.get(url, params=params)
            if response.status_code == 429 or response.status_code >= 500:
                wait = int(response.headers.get("Retry-After", "0") or 0) or 5 * (attempt + 1)
                last_error = httpx.HTTPStatusError(f"HTTP {response.status_code}", request=response.request, response=response)
                time.sleep(min(wait, 60))
                continue
            if response.status_code >= 400:
                raise RuntimeError(f"{url}: HTTP {response.status_code}")
            return response.json()
        except (httpx.TransportError, ValueError) as error:
            last_error = error
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"{url}: {last_error}")


def post_json(url: str, payload: dict, retries: int = 1):
    """POST JSON and return parsed JSON (Workday's public job search works this way)."""
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                              follow_redirects=True) as client:
                response = client.post(url, json=payload)
            if response.status_code == 429 or response.status_code >= 500:
                last_error = RuntimeError(f"HTTP {response.status_code}")
                time.sleep(5 * (attempt + 1))
                continue
            if response.status_code >= 400:
                raise RuntimeError(f"{url}: HTTP {response.status_code}")
            return response.json()
        except (httpx.TransportError, ValueError) as error:
            last_error = error
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"{url}: {last_error}")


def get_text(url: str, retries: int = 2) -> str:
    """GET a URL and return the body as text (RSS feeds, web pages)."""
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
                response = client.get(url)
            if response.status_code == 429 or response.status_code >= 500:
                last_error = RuntimeError(f"HTTP {response.status_code}")
                time.sleep(5 * (attempt + 1))
                continue
            if response.status_code >= 400:
                raise RuntimeError(f"{url}: HTTP {response.status_code}")
            return response.text
        except httpx.TransportError as error:
            last_error = error
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"{url}: {last_error}")


def head_or_get(url: str) -> httpx.Response:
    """Fetch a page (used for the live check). Follows redirects."""
    with httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        return client.get(url)
