"""Logging to data/logs/jobagent.log (rotated), with every secret blanked out."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def redact(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


class _RedactFilter(logging.Filter):
    def __init__(self, secrets: list[str]):
        super().__init__()
        self.secrets = secrets

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage(), self.secrets)
        record.args = ()
        return True


def setup_logging(log_dir: Path, secrets: list[str], verbose: bool = False) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    redactor = _RedactFilter(secrets)

    file_handler = RotatingFileHandler(log_dir / "jobagent.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    console = logging.StreamHandler()
    for handler in (file_handler, console):
        handler.setFormatter(formatter)
        handler.addFilter(redactor)

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    root.addHandler(file_handler)
    root.addHandler(console)
    # These libraries log every HTTP request, including the bot token in Telegram URLs.
    for noisy in ("httpx", "httpcore", "httpx2", "httpcore2", "telegram", "apscheduler", "google_genai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
