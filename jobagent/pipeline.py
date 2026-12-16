"""One scan, start to finish: fetch -> hard filters -> live check -> AI scoring -> report."""

from __future__ import annotations

import json
import logging
import threading
import time

from jobagent.config import Settings
from jobagent.db import Database, now_iso
from jobagent.filters import apply_filters
from jobagent.employer import verify_job
from jobagent.models import Job
from jobagent.text import parse_date
from jobagent.providers import AIRouter
from jobagent.scoring import score_jobs
from jobagent.sources import fetch_all

log = logging.getLogger(__name__)
_scan_lock = threading.Lock()          # never run two scans at once


class ScanAlreadyRunning(Exception):
    pass


def run_scan(settings: Settings, db: Database, router: AIRouter, use_ai: bool = True) -> dict:
    if not _scan_lock.acquire(blocking=False):
        raise ScanAlreadyRunning("a scan is already running")
    try:
        return _run(settings, db, router, use_ai)
    finally:
        _scan_lock.release()


def _run(settings: Settings, db: Database, router: AIRouter, use_ai: bool) -> dict:
    criteria = settings.criteria
    report = {"started_at": now_iso(), "fetched": 0, "new": 0, "passed": 0, "flagged": 0,
              "rejected": 0, "gone": 0, "employer_rejected": 0, "verified": 0, "unverified": 0,
              "scored": 0, "errors": {}, "problems": [], "ai_notes": []}
    router.events.clear()

    # 1. Fetch from every source
    jobs, errors = fetch_all(settings.targets)
    report["fetched"], report["errors"] = len(jobs), errors

    # 2. Hard filters on jobs we have not seen before
    known = db.known_ids()
    to_check = []
    for job in jobs:
        if job.id in known:
            continue
        result = apply_filters(job, criteria)
        db.insert_job(job, result)
        report["new"] += 1
        key = {"pass": "passed", "flag": "flagged", "reject": "rejected"}[result.status]
        report[key] += 1
        if result.status != "reject":
            to_check.append(job)

    # 3. Employer-page check: is it still open, and does the EMPLOYER say remote + recent?
    if criteria.get("freshness", {}).get("live_check", True):
        max_days = criteria.get("freshness", {}).get("max_age_days", 7)
        for job in to_check:
            _check_one(job, db, max_days, report)

    # 4. AI scoring (only jobs that survived, capped per scan to protect the free quota)
    if use_ai:
        limit = criteria.get("scoring", {}).get("max_jobs_per_scan", 30)
        rows = db.jobs_to_score(limit)
        if rows:
            report["scored"], report["problems"] = score_jobs(rows, router, settings.experience, criteria)
    report["ai_notes"] = list(router.events)

    report["finished_at"] = now_iso()
    db.log_scan(report)
    log.info("scan done: %s", {k: v for k, v in report.items() if k not in ("errors", "problems")})
    return report


def _check_one(job: Job, db: Database, max_days: int, report: dict) -> None:
    try:
        verdict = verify_job(job, max_days)
    except Exception as error:  # noqa: BLE001 - one odd page never stops a scan
        log.warning("employer check crashed for %s: %s", job.id, error)
        return
    db.save_verdict(job.id, verdict)
    report["gone"] += verdict.live is False
    report["employer_rejected"] += bool(verdict.rejects) and verdict.live is not False
    report["verified" if verdict.verified else "unverified"] += 1
    if ":" not in job.source:
        time.sleep(0.5)                     # be polite to boards and careers sites


def recheck(settings: Settings, db: Database, limit: int = 25) -> dict:
    """Run the employer-page check again on the current open matches (jobs stored before the check existed)."""
    if not _scan_lock.acquire(blocking=False):
        raise ScanAlreadyRunning("a scan is already running")
    try:
        max_days = settings.criteria.get("freshness", {}).get("max_age_days", 7)
        report = {"checked": 0, "gone": 0, "employer_rejected": 0, "verified": 0, "unverified": 0, "dropped": []}
        for row in db.jobs_to_recheck(limit):
            # The id is "<source>:<source_id>" and the source itself can hold a colon ("lever:jobgether"),
            # so cut the source off the front instead of splitting at the first colon.
            job = Job(source=row["source"], source_id=row["id"][len(row["source"]) + 1:], company=row["company"] or "",
                      title=row["title"] or "", url=row["url"] or "", apply_url=row["apply_url"] or "",
                      location_text=row["location_text"] or "", posted_at=parse_date(row["posted_at"]),
                      description=row["description"] or "")
            _check_one(job, db, max_days, report)
            report["checked"] += 1
            after = db.get_job(row["num"])
            if after["filter_status"] == "reject" or after["live"] == 0:
                reasons = json.loads(after["filter_reasons"] or "[]")
                why = "posting gone" if after["live"] == 0 else "; ".join(r for r in reasons if r.startswith("employer"))
                report["dropped"].append(f"#{row['num']} {row['title']} — {row['company']}: {why}")
        return report
    finally:
        _scan_lock.release()


def format_recheck(report: dict) -> str:
    lines = [f"🔁 Re-checked {report['checked']} open jobs on the employer's own page",
             f"✅ verified {report['verified']} · ⚠️ not verifiable {report['unverified']} · "
             f"❌ now rejected {report['employer_rejected']} · 🗑 gone {report['gone']}"]
    if report["dropped"]:
        lines.append("Removed from your list:")
        lines += [f"• {d}" for d in report["dropped"]]
    return "\n".join(lines)


def format_report(report: dict) -> str:
    lines = [
        f"🔎 Scan done: fetched {report['fetched']}, new {report['new']}",
        f"✅ passed {report['passed']} · 🟡 flagged {report['flagged']} · ❌ rejected {report['rejected']}",
        f"🗑 gone since posting: {report['gone']} · 🤖 scored {report['scored']}",
        f"🏢 employer page: verified {report.get('verified', 0)}, not verifiable {report.get('unverified', 0)}, "
        f"rejected {report.get('employer_rejected', 0)} (hybrid/on-site/old)",
    ]
    if report.get("errors"):
        lines.append("⚠️ Sources that failed: " + ", ".join(report["errors"].keys()))
    for note in report.get("ai_notes", []) + report.get("problems", []):
        lines.append(f"⚠️ {note}")
    return "\n".join(lines)
