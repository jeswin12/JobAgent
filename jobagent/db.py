"""SQLite storage. One file: data/jobagent.db. A new connection per call keeps it thread-safe."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from jobagent.models import FilterResult, Job, Score

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    num INTEGER PRIMARY KEY AUTOINCREMENT,   -- short number used in Telegram (/job 12)
    id TEXT UNIQUE NOT NULL,                 -- source:source_id
    source TEXT, company TEXT, title TEXT, url TEXT, apply_url TEXT,
    location_text TEXT, posted_at TEXT, salary_text TEXT, description TEXT,
    fetched_at TEXT, live_checked_at TEXT, live INTEGER,
    filter_status TEXT, filter_reasons TEXT, asks TEXT, labels TEXT,
    score INTEGER, role_family TEXT, summary TEXT, fit_reasons TEXT, gaps TEXT, red_flags TEXT,
    scored_at TEXT, score_attempts INTEGER DEFAULT 0, scored_by TEXT,
    status TEXT DEFAULT 'new',               -- new / applied / dropped
    notified_at TEXT,
    employer_url TEXT, verified INTEGER      -- verified = 1 when the employer's own page was read
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(filter_status, score);

CREATE TABLE IF NOT EXISTS drafts (
    job_id TEXT PRIMARY KEY, content TEXT, created_at TEXT, created_by TEXT
);

CREATE TABLE IF NOT EXISTS people (
    company_key TEXT PRIMARY KEY, content TEXT, created_at TEXT
);

CREATE TABLE IF NOT EXISTS api_calls (
    provider TEXT, day TEXT, count INTEGER, PRIMARY KEY (provider, day)
);

CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, finished_at TEXT,
    fetched INTEGER, new INTEGER, passed INTEGER, flagged INTEGER, rejected INTEGER,
    scored INTEGER, errors TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path):
        self.path = path
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
            for column, kind in (("employer_url", "TEXT"), ("verified", "INTEGER")):
                if column not in columns:                     # databases made before 10 Dec 2026
                    conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} {kind}")
            # RSS titles stored before the html-unescape fix
            conn.execute("UPDATE jobs SET title=replace(title,'&amp;','&'), company=replace(company,'&amp;','&') "
                         "WHERE title LIKE '%&amp;%' OR company LIKE '%&amp;%'")

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ---------- jobs ----------
    def known_ids(self) -> set[str]:
        with self.connect() as conn:
            return {row["id"] for row in conn.execute("SELECT id FROM jobs")}

    def insert_job(self, job: Job, result: FilterResult) -> None:
        with self.connect() as conn:
            conn.execute(
                """INSERT OR IGNORE INTO jobs
                (id, source, company, title, url, apply_url, location_text, posted_at, salary_text,
                 description, fetched_at, filter_status, filter_reasons, asks, labels)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    job.id, job.source, job.company, job.title, job.url, job.apply_url,
                    job.location_text, job.posted_at.isoformat() if job.posted_at else None,
                    _salary_label(job), job.description, now_iso(), result.status,
                    json.dumps(result.reasons), json.dumps(result.asks), json.dumps(result.labels),
                ),
            )

    def set_live(self, job_id: str, live: bool) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE jobs SET live=?, live_checked_at=? WHERE id=?", (int(live), now_iso(), job_id))

    def save_verdict(self, job_id: str, verdict) -> None:
        """Store the employer-page check. Rejects and flags are added to the job's filter result."""
        with self.connect() as conn:
            row = conn.execute("SELECT filter_status, filter_reasons FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                return
            status = row["filter_status"]
            reasons = [r for r in json.loads(row["filter_reasons"] or "[]")
                       if not r.startswith(("employer page", "employer text", "not verified on the employer",
                                            "real employer hidden"))]
            reasons += verdict.rejects + verdict.flags
            if verdict.rejects:
                status = "reject"
            elif verdict.flags and status == "pass":
                status = "flag"
            conn.execute(
                "UPDATE jobs SET filter_status=?, filter_reasons=?, live=COALESCE(?, live), live_checked_at=?, "
                "employer_url=?, verified=? WHERE id=?",
                (status, json.dumps(reasons), None if verdict.live is None else int(verdict.live), now_iso(),
                 verdict.employer_url or None, int(verdict.verified), job_id))

    def jobs_to_recheck(self, limit: int = 25) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """SELECT * FROM jobs WHERE filter_status IN ('pass','flag') AND status='new'
                   AND (live IS NULL OR live=1) ORDER BY COALESCE(score, -1) DESC, posted_at DESC LIMIT ?""",
                (limit,)).fetchall()

    def jobs_to_score(self, limit: int) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """SELECT * FROM jobs
                   WHERE filter_status IN ('pass','flag') AND score IS NULL AND score_attempts < 2
                     AND (live IS NULL OR live = 1) AND status = 'new'
                   ORDER BY posted_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()

    def save_score(self, score: Score, provider: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """UPDATE jobs SET score=?, role_family=?, summary=?, fit_reasons=?, gaps=?, red_flags=?,
                   scored_at=?, scored_by=?, score_attempts=score_attempts+1 WHERE id=?""",
                (score.score, score.role_family, score.summary, json.dumps(score.fit_reasons),
                 json.dumps(score.gaps), json.dumps(score.red_flags), now_iso(), provider, score.job_id),
            )

    def mark_score_failed(self, job_id: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE jobs SET score_attempts=score_attempts+1 WHERE id=?", (job_id,))

    def top_jobs(self, limit: int = 10, max_age_days: int = 10) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """SELECT * FROM jobs WHERE score IS NOT NULL AND status='new' AND (live IS NULL OR live=1)
                   AND filter_status != 'reject'
                   AND (posted_at IS NULL OR posted_at >= datetime('now', ?))
                   ORDER BY score DESC, posted_at DESC LIMIT ?""",
                (f"-{max_age_days} days", limit),
            ).fetchall()

    def unnotified_matches(self, threshold: int) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """SELECT * FROM jobs WHERE score >= ? AND notified_at IS NULL AND status='new'
                   AND (live IS NULL OR live=1) AND filter_status != 'reject' ORDER BY score DESC""",
                (threshold,),
            ).fetchall()

    def mark_notified(self, job_ids: list[str]) -> None:
        with self.connect() as conn:
            conn.executemany("UPDATE jobs SET notified_at=? WHERE id=?", [(now_iso(), i) for i in job_ids])

    def get_job(self, num: int) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute("SELECT * FROM jobs WHERE num=?", (num,)).fetchone()

    def set_status(self, num: int, status: str) -> bool:
        with self.connect() as conn:
            return conn.execute("UPDATE jobs SET status=? WHERE num=?", (status, num)).rowcount > 0

    def all_jobs(self) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute("SELECT * FROM jobs ORDER BY fetched_at DESC").fetchall()

    def recent_rejects(self, limit: int = 10) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                "SELECT num, company, title, filter_reasons FROM jobs WHERE filter_status='reject' "
                "ORDER BY num DESC LIMIT ?", (limit,)
            ).fetchall()

    # ---------- drafts ----------
    def save_draft(self, job_id: str, content: dict, provider: str) -> None:
        with self.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO drafts VALUES (?,?,?,?)",
                         (job_id, json.dumps(content), now_iso(), provider))

    def get_draft(self, job_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT content FROM drafts WHERE job_id=?", (job_id,)).fetchone()
            return json.loads(row["content"]) if row else None

    # ---------- referral contacts (cached per company) ----------
    def save_people(self, company_key: str, content: dict) -> None:
        with self.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO people VALUES (?,?,?)", (company_key, json.dumps(content), now_iso()))

    def get_people(self, company_key: str, max_age_days: int) -> dict | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT content FROM people WHERE company_key=? AND created_at >= datetime('now', ?)",
                (company_key, f"-{max_age_days} days")).fetchone()
            return json.loads(row["content"]) if row else None

    # ---------- AI quota ----------
    def calls_today(self, provider: str, day: str) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT count FROM api_calls WHERE provider=? AND day=?", (provider, day)).fetchone()
            return row["count"] if row else 0

    def add_call(self, provider: str, day: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO api_calls VALUES (?,?,1)
                   ON CONFLICT(provider, day) DO UPDATE SET count = count + 1""",
                (provider, day),
            )

    # ---------- settings (pause flag etc.) ----------
    def get_setting(self, key: str, default: str = "") -> str:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))

    # ---------- scan log ----------
    def log_scan(self, report: dict) -> None:
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO scans (started_at, finished_at, fetched, new, passed, flagged, rejected, scored, errors)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (report["started_at"], report["finished_at"], report["fetched"], report["new"],
                 report["passed"], report["flagged"], report["rejected"], report["scored"],
                 json.dumps(report["errors"])),
            )

    def last_scan(self) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute("SELECT * FROM scans ORDER BY id DESC LIMIT 1").fetchone()

    def counts(self) -> dict:
        with self.connect() as conn:
            rows = conn.execute("SELECT filter_status, COUNT(*) n FROM jobs GROUP BY filter_status").fetchall()
            scored = conn.execute("SELECT COUNT(*) n FROM jobs WHERE score IS NOT NULL").fetchone()["n"]
            applied = conn.execute("SELECT COUNT(*) n FROM jobs WHERE status='applied'").fetchone()["n"]
        counts = {row["filter_status"]: row["n"] for row in rows}
        counts.update(scored=scored, applied=applied)
        return counts


def _salary_label(job: Job) -> str:
    if job.salary_max or job.salary_min:
        low = f"{job.salary_min:,.0f}" if job.salary_min else "?"
        high = f"{job.salary_max:,.0f}" if job.salary_max else "?"
        return f"{job.salary_currency} {low}–{high} per {job.salary_period or 'year'}".strip()
    return job.salary_text or ""
