"""Telegram bot: Jez's remote control, plus the twice-daily scan schedule.

Long polling: the laptop asks Telegram for new messages, so no webhook,
no public address and no tunnel are needed.
Only TELEGRAM_ALLOWED_CHAT_ID gets answers; everyone else is ignored.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from telegram import LinkPreviewOptions, Update
from telegram.error import NetworkError, TimedOut
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from jobagent import __version__
from jobagent.config import Settings
from jobagent.db import Database
from jobagent.drafts import format_drafts, make_drafts
from jobagent.export import export_tracker
from jobagent.manual import CannotRead, check
from jobagent.logging_setup import redact
from jobagent.pipeline import ScanAlreadyRunning, format_recheck, format_report, recheck, run_scan
from jobagent.text import parse_date
from jobagent import people as people_mod
from jobagent.providers import AIRouter
from jobagent.providers.base import ProviderError

log = logging.getLogger(__name__)
MAX_MESSAGE = 4000          # Telegram's limit is 4096 characters
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)
# A busy or just-woken laptop can start a job a few seconds late; the scheduler's default (1 s) then
# silently SKIPS it (seen 14 Dec 2026: catch-up scan "missed by 0:00:03"). Allow up to 1 hour late.
LATE_OK = {"misfire_grace_time": 3600, "coalesce": True}

SOURCE_CREDIT = {
    "himalayas": "via Himalayas (himalayas.app)",
    "remotive": "via Remotive (remotive.com)",
    "remoteok": "via Remote OK (remoteok.com)",
    "workingnomads": "via Working Nomads (workingnomads.com)",
    "weworkremotely": "via We Work Remotely (weworkremotely.com)",
    "jobicy": "via Jobicy (jobicy.com)",
    "realworkfromanywhere": "via Real Work From Anywhere (realworkfromanywhere.com)",
    "jobgether": "via Jobgether (jobgether.com)",
    "remotejobs": "via RemoteJobs.org (remotejobs.org)",
    "manual": "sent by you with /check",
}

HELP = """JobAgent commands
/scan – run a scan now
/jobs – top matches
/job N – full detail for job N
/check LINK or TEXT – score a job you found yourself
/draft N – 3 outreach drafts for job N (/draft N new = rewrite)
/people N – people at that company to ask for a referral, with emails if found
   (/people N new = search again, /people N company.com = use this website)
/applied N – mark job N as applied
/drop N – hide job N
/rejects – last 10 rejected jobs and why
/recheck – re-check your open jobs on the employers' own pages
/export – Excel tracker
/pause – stop scheduled scans
/resume – restart scheduled scans
/status – health check
JobAgent never applies or sends anything for you."""


class JobBot:
    def __init__(self, settings: Settings, db: Database):
        if not settings.telegram_token or settings.allowed_chat_id is None:
            raise SystemExit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_CHAT_ID in .env first "
                             "(run: python -m jobagent whoami)")
        self.settings = settings
        self.db = db
        self.router = AIRouter(settings, db)
        self.zone = ZoneInfo(settings.timezone)
        self.threshold = settings.criteria.get("scoring", {}).get("push_score_threshold", 70)

    # ---------- wiring ----------
    def run(self) -> None:
        self._single_instance()
        app = Application.builder().token(self.settings.telegram_token).post_init(self._on_start).build()
        only_me = filters.Chat(chat_id=self.settings.allowed_chat_id)
        commands = {
            "start": self.cmd_help, "help": self.cmd_help, "scan": self.cmd_scan, "jobs": self.cmd_jobs,
            "job": self.cmd_job, "check": self.cmd_check, "draft": self.cmd_draft, "people": self.cmd_people, "applied": self.cmd_applied, "drop": self.cmd_drop,
            "rejects": self.cmd_rejects, "export": self.cmd_export, "pause": self.cmd_pause,
            "resume": self.cmd_resume, "status": self.cmd_status, "recheck": self.cmd_recheck,
        }
        for name, handler in commands.items():
            app.add_handler(CommandHandler(name, handler, filters=only_me))
        # Anything else from you (typos like /4082, plain text) gets a hint instead of silence.
        app.add_handler(MessageHandler(only_me & filters.TEXT, self.on_unknown))
        app.add_error_handler(self._on_error)

        for at in self.settings.scan_times:
            hour, minute = (int(x) for x in at.split(":"))
            app.job_queue.run_daily(self._scheduled_scan, time=dtime(hour, minute, tzinfo=self.zone), name=f"scan {at}",
                                    job_kwargs=LATE_OK)

        log.info("JobAgent %s starting; scans at %s %s", __version__, self.settings.scan_times, self.settings.timezone)
        # bootstrap_retries=-1: if Wi-Fi is down at boot, keep retrying instead of crashing.
        app.run_polling(bootstrap_retries=-1, drop_pending_updates=False)

    def _single_instance(self) -> None:
        """Two copies polling the same bot make Telegram return 'Conflict' errors. Hold a local port as a lock."""
        import socket
        self._lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self._lock.bind(("127.0.0.1", 47653))
        except OSError:
            raise SystemExit("JobAgent is already running on this laptop (check Task Scheduler or another window).")

    async def _on_start(self, app: Application) -> None:
        missed = self.missed_scan_time()
        note = f"\n⏰ Missed the {missed} scan while off: running it in 1 minute." if missed else ""
        await self._send(app, f"🟢 JobAgent {__version__} started. Scans at {', '.join(self.settings.scan_times)} "
                              f"({self.settings.timezone}). Send /help for commands.{note}")
        if missed:
            app.job_queue.run_once(self._scheduled_scan, when=60, name="catch-up scan", job_kwargs=LATE_OK)

    def missed_scan_time(self, now: datetime | None = None) -> str:
        """The latest scan time today that has passed with no scan since. '' if none was missed or paused."""
        if self.db.get_setting("paused") == "1":
            return ""
        now = now or datetime.now(self.zone)
        due = []
        for at in self.settings.scan_times:
            hour, minute = (int(x) for x in at.split(":"))
            moment = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if moment <= now:
                due.append((moment, at))
        if not due:
            return ""
        moment, label = max(due)
        last = self.db.last_scan()
        finished = parse_date(last["finished_at"]) if last else None
        return label if finished is None or finished < moment else ""

    async def _on_error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        error = context.error
        if isinstance(error, (NetworkError, TimedOut)):
            log.warning("network hiccup: %s", error)      # Telegram retries these by itself
            return
        log.error("bot error", exc_info=error)
        await self._send(context.application, f"❌ JobAgent error: {type(error).__name__}: {self._clean(str(error))[:300]}")

    # ---------- scans ----------
    async def _scheduled_scan(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        if self.db.get_setting("paused") == "1":
            log.info("scheduled scan skipped (paused)")
            return
        await self._scan_and_report(context.application, announce=False)

    async def _scan_and_report(self, app: Application, announce: bool) -> None:
        try:
            report = await asyncio.to_thread(run_scan, self.settings, self.db, self.router)
        except ScanAlreadyRunning:
            if announce:
                await self._send(app, "⏳ A scan is already running.")
            return
        except Exception as error:  # noqa: BLE001 - any crash becomes a phone alert
            log.exception("scan failed")
            await self._send(app, f"❌ Scan failed: {type(error).__name__}: {self._clean(str(error))[:300]}")
            return

        matches = self.db.unnotified_matches(self.threshold)
        if announce or matches or report["errors"] or report["problems"]:
            await self._send(app, format_report(report) + f"\n⭐ new matches ≥{self.threshold}: {len(matches)}")
        for row in matches:
            await self._send(app, self._card(row))
        self.db.mark_notified([row["id"] for row in matches])

    # ---------- commands ----------
    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._reply(update, HELP)

    async def cmd_scan(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._reply(update, "🔎 Scanning… this can take a few minutes.")
        await self._scan_and_report(context.application, announce=True)

    async def cmd_jobs(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        rows = self.db.top_jobs(10)
        if not rows:
            await self._reply(update, "No scored jobs yet. Try /scan.")
            return
        lines = ["Top matches (send /job N for detail):"]
        for row in rows:
            flag = " 🟡" if row["filter_status"] == "flag" else ""
            lines.append(f"#{row['num']} · {row['score']} · {row['title']} — {row['company']}{flag}")
        await self._reply(update, "\n".join(lines))

    async def cmd_job(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        row = await self._job_from_args(update, context)
        if row:
            await self._reply(update, self._detail(row))

    async def cmd_check(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        text = (update.effective_message.text or "").partition(" ")[2].strip()
        if not text:
            await self._reply(update, "Send /check followed by a job link, or by the full job text.")
            return
        await self._reply(update, "🔍 Checking…")
        try:
            row, result = await asyncio.to_thread(check, text, self.settings, self.db, self.router)
        except CannotRead as error:
            await self._reply(update, f"⚠️ {error}")
            return
        except ProviderError as error:
            await self._reply(update, f"❌ AI unavailable: {self._clean(str(error))[:300]}")
            return
        if result.status == "reject":
            await self._reply(update, f"❌ Breaks your rules (#{row['num']}):\n• " + "\n• ".join(result.reasons))
            return
        await self._reply(update, self._detail(row))

    async def cmd_draft(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        row = await self._job_from_args(update, context)
        if not row:
            return
        fresh = len(context.args) > 1 and context.args[1].lower() == "new"
        cached = None if fresh else self.db.get_draft(row["id"])
        if cached:
            drafts, problems = cached.get("drafts", {}), cached.get("problems", [])
        else:
            await self._reply(update, "✍️ Writing drafts…")
            try:
                drafts, problems, provider = await asyncio.to_thread(make_drafts, row, self.router, self.settings.experience)
            except ProviderError as error:
                await self._reply(update, f"❌ AI unavailable: {self._clean(str(error))[:300]}")
                return
            self.db.save_draft(row["id"], {"drafts": drafts, "problems": problems}, provider)
        for message in format_drafts(row, drafts, problems):
            await self._reply(update, message)

    async def cmd_people(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        row = await self._job_from_args(update, context)
        if not row:
            return
        extra = [a.lower() for a in context.args[1:]]
        fresh = "new" in extra
        domain = next((a.removeprefix("https://").removeprefix("http://").removeprefix("www.").strip("/")
                       for a in extra if "." in a), "")
        company, title = row["company"] or "", row["title"] or ""
        key = (domain or company).strip().lower()
        month = datetime.now(self.zone).strftime("%Y-%m")
        used = self.db.calls_today("hunter", month)
        left = max(self.settings.hunter_monthly_limit - used, 0)

        cached = None if fresh else self.db.get_people(key, people_mod.CACHE_DAYS)
        if cached:
            result = people_mod.PeopleResult(**{**cached, "people": [people_mod.Person(**p) for p in cached["people"]]})
            await self._reply(update, people_mod.format_people(row["num"], company, title, result, cached=True,
                                                               credits_left=left if self.settings.hunter_api_key else None))
            return

        result, error = None, ""
        if not self.settings.hunter_api_key:
            error = "No HUNTER_API_KEY in .env, so no emails yet. The free search links below still work."
        elif left <= 0:
            error = (f"JobAgent has used its {self.settings.hunter_monthly_limit} Hunter searches this month. "
                     "Use the free links below.")
        else:
            await self._reply(update, f"🔎 Looking up people at {company}… (uses 1 Hunter search)")
            try:
                result = await asyncio.to_thread(people_mod.hunter_search, self.settings.hunter_api_key, company, domain)
                self.db.add_call("hunter", month)
                left -= 1
                self.db.save_people(key, {**result.__dict__, "people": [p.__dict__ for p in result.people]})
            except people_mod.PeopleError as e:
                error = self._clean(str(e))
        await self._reply(update, people_mod.format_people(row["num"], company, title, result, error=error,
                                                           credits_left=left if self.settings.hunter_api_key else None))

    async def cmd_recheck(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._reply(update, "🔁 Checking your open jobs on the employers' own pages… (a minute or two)")
        try:
            report = await asyncio.to_thread(recheck, self.settings, self.db)
        except ScanAlreadyRunning:
            await self._reply(update, "⏳ A scan is running. Try /recheck when it finishes.")
            return
        await self._reply(update, format_recheck(report))

    async def on_unknown(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        text = (update.effective_message.text or "").strip()
        number = re.fullmatch(r"/?\s*#?(\d{1,6})", text)
        if number:
            await self._reply(update, f"Did you mean /job {number.group(1)} ? Type the word job, a space, then the number.")
            return
        word = text.split()[0] if text.startswith("/") else ""
        hint = f"I don't know {word}." if word else "I only understand commands."
        await self._reply(update, f"{hint} Send /help for the list. Job details: /job N (for example /job 12).")

    async def cmd_applied(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._set_status(update, context, "applied", "applied", "✅ Marked #{n} as applied. Now find 3 people: /people {n}, then /draft {n}")

    async def cmd_drop(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._set_status(update, context, "drop", "dropped", "🗑 Hid #{n}.")

    async def cmd_rejects(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        rows = self.db.recent_rejects(10)
        if not rows:
            await self._reply(update, "No rejected jobs yet.")
            return
        lines = ["Last 10 rejected (check the filter is right):"]
        for row in rows:
            reasons = "; ".join(json.loads(row["filter_reasons"] or "[]"))
            lines.append(f"#{row['num']} {row['title']} — {row['company']}\n   ↳ {reasons}")
        await self._reply(update, "\n".join(lines))

    async def cmd_export(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        path = await asyncio.to_thread(export_tracker, self.db, self.settings.export_dir)
        with path.open("rb") as file:
            await update.effective_chat.send_document(document=file, filename=path.name)

    async def cmd_pause(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        self.db.set_setting("paused", "1")
        await self._reply(update, "⏸ Scheduled scans paused. /resume to restart. /scan still works.")

    async def cmd_resume(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        self.db.set_setting("paused", "0")
        await self._reply(update, "▶️ Scheduled scans back on.")

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        last = self.db.last_scan()
        counts = self.db.counts()
        remaining = self.router.remaining("gemini")
        lines = [
            f"JobAgent {__version__}",
            f"Scheduled scans: {'PAUSED' if self.db.get_setting('paused') == '1' else 'on'} "
            f"at {', '.join(self.settings.scan_times)} ({self.settings.timezone})",
            f"AI: {self.settings.llm_provider} → fallback {self.settings.llm_fallback or 'none'}",
            f"Gemini calls left today: {remaining} of {self.settings.gemini_daily_limit}" if remaining is not None else "",
            f"Jobs stored: passed {counts.get('pass', 0)}, flagged {counts.get('flag', 0)}, "
            f"rejected {counts.get('reject', 0)}, scored {counts['scored']}, applied {counts['applied']}",
        ]
        if last:
            errors = json.loads(last["errors"] or "{}")
            lines.append(f"Last scan finished {last['finished_at']} UTC: new {last['new']}, scored {last['scored']}")
            if errors:
                lines.append("Failed sources last scan: " + ", ".join(errors))
        else:
            lines.append("No scans yet.")
        await self._reply(update, "\n".join(line for line in lines if line))

    # ---------- helpers ----------
    async def _job_from_args(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not context.args or not context.args[0].lstrip("#").isdigit():
            await self._reply(update, "Add the job number, e.g. /job 12")
            return None
        row = self.db.get_job(int(context.args[0].lstrip("#")))
        if not row:
            await self._reply(update, "No job with that number.")
        return row

    async def _set_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE,
                          command: str, status: str, done: str) -> None:
        if not context.args or not context.args[0].lstrip("#").isdigit():
            await self._reply(update, f"Add the job number, e.g. /{command} 12")
            return
        number = int(context.args[0].lstrip("#"))
        if self.db.set_status(number, status):
            await self._reply(update, done.format(n=number))
        else:
            await self._reply(update, "No job with that number.")

    def _card(self, row) -> str:
        flag = "\n🟡 " + "; ".join(json.loads(row["filter_reasons"] or "[]")) if row["filter_status"] == "flag" else ""
        check = "\n✅ remote + date confirmed on employer page" if row["verified"] else \
            "\n⚠️ NOT verified on the employer's page: check before applying"
        return (f"⭐ #{row['num']} · score {row['score']}\n{row['title']} — {row['company']}\n"
                f"{row['summary'] or ''}{flag}{check}\n/job {row['num']} for detail")

    def _detail(self, row) -> str:
        def items(key: str) -> str:
            values = json.loads(row[key] or "[]")
            return "\n".join(f"• {v}" for v in values) if values else "• none"

        source = row["source"]
        credit = SOURCE_CREDIT.get(source, f"company careers page ({source.split(':')[0].title()})")
        labels = json.loads(row["labels"] or "[]")
        parts = [
            f"#{row['num']} {row['title']}\n{row['company']} · score {row['score'] if row['score'] is not None else 'not scored'}"
            + (f" · family {row['role_family']}" if row["role_family"] and row["role_family"] != "none" else ""),
            f"📍 {row['location_text'] or 'not stated'}\n🗓 posted {str(row['posted_at'] or 'unknown')[:10]}"
            f"\n💰 {row['salary_text'] or 'not stated'}",
        ]
        if labels:
            parts.append("🏷 " + "; ".join(labels))
        if row["summary"]:
            parts.append(row["summary"])
        parts += [f"Why it fits:\n{items('fit_reasons')}", f"Gaps:\n{items('gaps')}", f"Red flags:\n{items('red_flags')}"]
        if row["filter_status"] == "flag":
            parts.append(f"🟡 Check:\n{items('filter_reasons')}")
        parts.append(f"Ask in first screen:\n{items('asks')}")
        parts.append(f"🔗 {row['url']}\n{credit}")
        if row["employer_url"] and row["employer_url"] != row["url"]:
            parts.append(f"🏢 Employer page: {row['employer_url']}")
        parts.append("✅ Remote status and date checked on the employer's own page." if row["verified"] else
                     "⚠️ Not verified on the employer's own page. Open their careers page first.")
        if row["apply_url"] and row["apply_url"] != row["url"]:
            parts.append(f"Apply: {row['apply_url']}")
        parts.append("Before applying: open the company's own page and confirm the Apply button is live.\n"
                     f"/draft {row['num']} · /applied {row['num']} · /drop {row['num']}")
        return "\n\n".join(parts)

    def _clean(self, text: str) -> str:
        return redact(text, self.settings.secrets())

    async def _reply(self, update: Update, text: str) -> None:
        for chunk in split_message(text):
            await update.effective_chat.send_message(chunk, link_preview_options=NO_PREVIEW)

    async def _send(self, app: Application, text: str) -> None:
        try:
            for chunk in split_message(text):
                await app.bot.send_message(self.settings.allowed_chat_id, chunk, link_preview_options=NO_PREVIEW)
        except Exception:  # noqa: BLE001 - never let an alert crash the bot
            log.exception("could not send Telegram message")


def split_message(text: str, limit: int = MAX_MESSAGE) -> list[str]:
    """Split long text on line breaks so nothing is cut off silently."""
    chunks, current = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            chunks.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) + 1 > limit:
            chunks.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        chunks.append(current)
    return chunks or [""]
