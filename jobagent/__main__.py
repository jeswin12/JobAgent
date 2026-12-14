"""Command line.

  python -m jobagent              start the bot and the scheduled scans (normal use)
  python -m jobagent scan         one scan in the terminal, no AI (Milestone 1 test)
  python -m jobagent scan --ai    one scan with AI scoring (Milestone 2 test)
  python -m jobagent check URL    filter and score one job you found yourself
  python -m jobagent top          show the best scored jobs
  python -m jobagent rejects      show recent rejects and why
  python -m jobagent recheck      re-check open jobs on the employers' own pages
  python -m jobagent discover     test the companies in config/candidates.yaml (--add to keep the good ones)
  python -m jobagent test-targets test every company board in config/targets.yaml
  python -m jobagent export       write the Excel tracker
  python -m jobagent check-ai     send one tiny request to each AI provider
  python -m jobagent whoami       find your Telegram chat ID
  python -m jobagent --version
"""

from __future__ import annotations

import argparse
import json
import sys

from jobagent import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobagent", description="Personal job-hunting agent")
    parser.add_argument("--version", action="version", version=f"JobAgent {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command")
    scan = sub.add_parser("scan", help="run one scan in the terminal")
    scan.add_argument("--ai", action="store_true", help="also score with AI")
    one = sub.add_parser("check", help="filter and score one job: a link or a text file")
    one.add_argument("link_or_file")
    sub.add_parser("top", help="show best scored jobs")
    sub.add_parser("rejects", help="show recent rejects")
    sub.add_parser("recheck", help="re-check open jobs on the employers' own pages")
    disc = sub.add_parser("discover", help="find and test company career boards (config/candidates.yaml)")
    disc.add_argument("company", nargs="?", default="", help="one company name (default: every candidate)")
    disc.add_argument("--add", action="store_true", help="append working boards to config/targets.yaml")
    disc.add_argument("--source", default="candidates",
                      help="candidates, bigit, remoteintech or all (comma-separated). Default: candidates")
    disc.add_argument("--until", default="", help="stop starting new tests at this local time, e.g. 11:30")
    disc.add_argument("--workers", type=int, default=6, help="companies tested at the same time (default 6)")
    disc.add_argument("--retest", action="store_true", help="test again even if tested in the last 14 days")
    sub.add_parser("test-targets", help="test every board in config/targets.yaml")
    sub.add_parser("export", help="write the Excel tracker")
    sub.add_parser("check-ai", help="test the AI providers")
    sub.add_parser("whoami", help="find your Telegram chat ID")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")        # Windows console + emojis

    from jobagent.config import load_settings
    from jobagent.db import Database
    from jobagent.logging_setup import setup_logging

    settings = load_settings()
    setup_logging(settings.log_dir, settings.secrets(), args.verbose)
    db = Database(settings.db_path)

    if args.command is None:
        from jobagent.bot import JobBot
        JobBot(settings, db).run()
        return 0

    if args.command == "scan":
        from jobagent.pipeline import format_report, run_scan
        from jobagent.providers import AIRouter
        report = run_scan(settings, db, AIRouter(settings, db), use_ai=args.ai)
        print(format_report(report))
        for source, error in report["errors"].items():
            print(f"  {source}: {error}")
        return 0

    if args.command == "check":
        from pathlib import Path
        from jobagent.manual import CannotRead, check
        from jobagent.providers import AIRouter
        source = args.link_or_file
        text = Path(source).read_text(encoding="utf-8") if Path(source).is_file() else source
        try:
            row, result = check(text, settings, db, AIRouter(settings, db))
        except CannotRead as error:
            print(error)
            return 1
        print(f"#{row['num']} {result.status.upper()} score={row['score']}")
        for line in result.reasons + result.asks:
            print("  -", line)
        return 0

    if args.command == "top":
        for row in db.top_jobs(15):
            print(f"#{row['num']:<5} {row['score']:>3}  {row['title']} — {row['company']}  [{row['filter_status']}]")
        return 0

    if args.command == "rejects":
        for row in db.recent_rejects(25):
            print(f"#{row['num']:<5} {row['title']} — {row['company']}\n       {'; '.join(json.loads(row['filter_reasons']))}")
        return 0

    if args.command == "discover":
        from jobagent import discover
        if args.company:
            print(discover.format_row(discover.find_board(args.company)))
            return 0
        sources = ["candidates", "bigit", "remoteintech"] if args.source == "all" else args.source.split(",")
        discover.run_big(sources, until=args.until, workers=args.workers, add=args.add, retest=args.retest)
        return 0

    if args.command == "test-targets":
        from jobagent import discover
        for target in settings.targets:
            print(discover.format_row(discover.test_board(target.get("name", ""), target.get("ats", ""),
                                                          str(target.get("slug", "")))), flush=True)
        return 0

    if args.command == "recheck":
        from jobagent.pipeline import format_recheck, recheck
        print(format_recheck(recheck(settings, db)))
        return 0

    if args.command == "export":
        from jobagent.export import export_tracker
        print(export_tracker(db, settings.export_dir))
        return 0

    if args.command == "check-ai":
        from jobagent.providers import build_provider
        for name in [p for p in (settings.llm_provider, settings.llm_fallback) if p]:
            try:
                reply = build_provider(name, settings).complete_json(
                    "Reply with JSON only.", 'Return {"ok": true}')
                print(f"{name}: OK -> {reply.strip()[:80]}")
            except Exception as error:  # noqa: BLE001
                print(f"{name}: FAILED -> {type(error).__name__}: {error}")
        return 0

    if args.command == "whoami":
        return whoami(settings.telegram_token)
    return 1


def whoami(token: str) -> int:
    """Print the chat IDs of people who recently messaged the bot."""
    import httpx

    if not token:
        print("Put TELEGRAM_BOT_TOKEN in .env first.")
        return 1
    response = httpx.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=30)
    updates = response.json().get("result", [])
    if not updates:
        print("No messages yet. Open your bot in Telegram, send it 'hi', then run this again.")
        return 1
    seen = set()
    for update in updates:
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat") or {}
        if chat.get("id") and chat["id"] not in seen:
            seen.add(chat["id"])
            print(f"chat id {chat['id']}  ({chat.get('first_name', '')} {chat.get('username', '')})")
    print("Copy YOUR chat id into TELEGRAM_ALLOWED_CHAT_ID in .env")
    return 0


if __name__ == "__main__":
    sys.exit(main())
