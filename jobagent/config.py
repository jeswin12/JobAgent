"""Loads settings from .env and the files in config/.

Secrets (API keys, bot token) come only from .env, which git ignores.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _env_int(name: str, default: int) -> int:
    value = _env(name)
    return int(value) if value else default


@dataclass
class Settings:
    telegram_token: str = ""
    allowed_chat_id: int | None = None

    llm_provider: str = "gemini"
    llm_fallback: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_daily_limit: int = 15
    gemini_min_gap_seconds: int = 7
    ollama_model: str = "llama3.2:3b"
    ollama_host: str = "http://localhost:11434"
    anthropic_api_key: str = ""
    claude_model: str = "claude-haiku-4-5"
    hunter_api_key: str = ""
    hunter_monthly_limit: int = 25

    timezone: str = "Asia/Kolkata"
    scan_times: list[str] = field(default_factory=lambda: ["09:00", "18:00"])

    criteria: dict = field(default_factory=dict)
    targets: list[dict] = field(default_factory=list)
    experience: str = ""

    db_path: Path = DATA_DIR / "jobagent.db"
    log_dir: Path = DATA_DIR / "logs"
    export_dir: Path = DATA_DIR / "exports"

    def secrets(self) -> list[str]:
        """Every secret value, so logs and messages can hide them."""
        return [s for s in (self.telegram_token, self.gemini_api_key, self.anthropic_api_key, self.hunter_api_key) if s]


def load_settings(env_file: Path | None = None) -> Settings:
    load_dotenv(env_file or ROOT / ".env")

    chat_id = _env("TELEGRAM_ALLOWED_CHAT_ID")
    settings = Settings(
        telegram_token=_env("TELEGRAM_BOT_TOKEN"),
        allowed_chat_id=int(chat_id) if chat_id.lstrip("-").isdigit() else None,
        llm_provider=_env("LLM_PROVIDER", "gemini").lower(),
        llm_fallback=_env("LLM_FALLBACK", "").lower(),
        gemini_api_key=_env("GEMINI_API_KEY"),
        gemini_model=_env("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        gemini_daily_limit=_env_int("GEMINI_DAILY_LIMIT", 15),
        gemini_min_gap_seconds=_env_int("GEMINI_MIN_SECONDS_BETWEEN_CALLS", 7),
        ollama_model=_env("OLLAMA_MODEL", "llama3.2:3b"),
        ollama_host=_env("OLLAMA_HOST", "http://localhost:11434"),
        anthropic_api_key=_env("ANTHROPIC_API_KEY"),
        claude_model=_env("CLAUDE_MODEL", "claude-haiku-4-5"),
        hunter_api_key=_env("HUNTER_API_KEY"),
        hunter_monthly_limit=_env_int("HUNTER_MONTHLY_LIMIT", 25),
        timezone=_env("TIMEZONE", "Asia/Kolkata"),
        scan_times=[t.strip() for t in _env("SCAN_TIMES", "09:00,18:00").split(",") if t.strip()],
    )
    settings.criteria = load_yaml(CONFIG_DIR / "criteria.yaml")
    settings.targets = load_yaml(CONFIG_DIR / "targets.yaml").get("companies", []) or []
    experience = CONFIG_DIR / "experience.md"            # private, git-ignored
    if not experience.exists():
        experience = CONFIG_DIR / "experience.example.md"  # public template
    settings.experience = experience.read_text(encoding="utf-8")

    for folder in (DATA_DIR, settings.log_dir, settings.export_dir):
        folder.mkdir(parents=True, exist_ok=True)
    return settings


def load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}
