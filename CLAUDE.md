# CLAUDE.md — JobAgent

Read this file at the start of every session. It is the source of truth for this project.

## What this is
JobAgent is a personal job-hunting agent for Jez (Jeswin Joy). It runs on his Windows laptop, finds remote jobs that fit his rules, scores them against his confirmed experience, drafts outreach notes, and reports to his phone through a Telegram bot. It is also a public GitHub portfolio project that shows AI implementation work.

Jez is not a developer. He drives Claude Code himself and must be able to explain every part of this project in an interview. So:
- Explain what you are about to do in plain language before you do it.
- Keep code simple and readable over clever. Short files, clear names, comments where the "why" isn't obvious.
- Build one milestone at a time (see BUILD_PLAN.md). Stop at the end of each milestone, show how to test it, and wait for Jez's review. Do not start the next milestone or add features that are not in the current one.

## Hard rules (never break these)
1. **Never apply, never submit, never send.** The agent finds, filters, scores and drafts. Jez clicks Apply and sends every message himself.
2. **No LinkedIn automation of any kind** (no scraping, no logins, no messages). Ban risk.
3. **Secrets live only in `.env`** (git-ignored). Never hard-code, print, log or commit an API key or bot token. Never ask Jez to paste a key into chat. `.env.example` holds placeholder names only.
4. **The Telegram bot answers only Jez.** Every handler checks the sender's chat ID against `TELEGRAM_ALLOWED_CHAT_ID` and ignores everyone else silently.
5. **Send the AI provider only job posts and the experience file.** No contact details, no documents, no personal identifiers.
6. **Honesty in drafts.** Only claims from `config/experience.md`. Never claim Python, SQL, B2B SaaS employment, Confluence, client-facing release notes, red-teaming, LLM-eval tooling, or any invented number or percentage. No placeholder brackets left in text Jez will paste.
7. **Respect job sources.** Use documented public APIs and public ATS boards only. Follow each source's terms (request limits, attribution/link-back). Identify the client with a clear User-Agent. Cache results; never hammer an endpoint.

## Stack
- Python 3.12 in a `.venv` inside the project folder (Windows 11). No conda.
- `httpx` — HTTP calls to job sources.
- `python-telegram-bot[job-queue]` v21+ — bot with **long polling** (no webhook, no tunnel) and the built-in scheduler.
- `google-genai` — Gemini API (main brain, free tier).
- `ollama` — local model fallback (3B–8B, CPU only; the laptop has no useful GPU).
- `anthropic` — optional provider, off by default.
- `sqlite3` (standard library) — storage. `openpyxl` — Excel export. `python-dotenv` — loads `.env`. `pytest` — tests.

One long-running process (`python -m jobagent`) runs the bot and the scheduled scans together. Windows Task Scheduler starts it at log-on.

## Folder layout
```
JobAgent/
  CLAUDE.md  BUILD_PLAN.md  README.md
  .env  .env.example  .gitignore  requirements.txt
  config/
    criteria.yaml     # hard filters (editable by Jez, no code changes needed)
    experience.md     # confirmed experience the scorer and drafts may use
    targets.yaml      # target companies + their ATS board type and slug
  jobagent/
    __main__.py       # starts bot + scheduler
    sources/          # one file per job source, all return the same Job shape
    filters.py        # hard filters in code (no AI)
    scoring.py        # builds prompts, parses AI output
    providers/        # base.py + gemini.py + ollama.py + claude.py
    drafts.py         # outreach notes
    bot.py            # Telegram commands
    db.py             # SQLite access
    export.py         # Excel tracker
  data/               # jobagent.db, exports, logs (git-ignored)
  tests/
```

## Data model (minimum)
`jobs`: id (source + source job id), source, company, title, url, apply_url, location_text, remote_scope, posted_at, salary_text, description, fetched_at, live_checked_at, filter_status (pass / reject / flag), filter_reasons, score, fit_reasons, gaps, red_flags, status (new / shortlisted / applied / dropped), notified_at.

## Filtering: code first, AI second
Cheap, certain checks happen in code so the AI only sees jobs worth scoring. Rules come from `config/criteria.yaml`:
- Employer not Canadian / not Canadian-HQ (company blocklist + location signals).
- Fully remote; open to worldwide, anywhere, a region including India (APAC, Asia), or India.
- Reject any requirement for work authorization, residency, citizenship, visa sponsorship or clearance outside India.
- Posted ≤ 7 days ago, and the apply page is live today (fetch the company/ATS URL and confirm it still resolves to the posting).
- Level 0–3 years: reject a stated minimum above 3 years; reject senior / lead / manager / principal titles.
- Not coding-primary (Python/SQL/software engineering as the main requirement). English only.
- No TEER 4 customer-service / call-centre roles. Reject scam signals (pay-to-start, Telegram/WhatsApp-only contact, commission-only).
- Pay: reject if stated pay is clearly below ₹8 LPA; if unstated or straddling → **flag** "ask salary in first screen".
- Shift: must end by 2:00 am IST or start 3:00 am IST or later, max 5 days/week; if unstated → **flag** "ask shift timing in first screen".

Keyword filters are blunt. When code can't decide, mark the job `flag` with the reason and let the scorer judge it. Every reject stores its reason so Jez can audit the filter from his phone.

## AI provider rules
- One interface (`providers/base.py`) with `score_jobs(jobs, experience) -> list[Score]` and `draft_notes(job, experience) -> Drafts`. Pick the provider with `LLM_PROVIDER` in `.env` (`gemini` | `ollama` | `claude`).
- Fallback chain: Gemini → Ollama. On a 429 or outage, switch for that run and tell Jez on Telegram.
- **The Gemini free tier is small and Google has cut it before.** Check the live limits in AI Studio; do not trust numbers in blog posts or old docs. Design for very few requests per day: score several jobs per request (batch), cache every score by job id, never re-score a job, and keep a daily call counter that stops before the limit and reports it.
- Ask for JSON output with a fixed schema; validate it; on invalid output retry once, then mark the job `score_failed` instead of guessing.

## Telegram commands (v1)
`/scan` run a scan now · `/jobs` list top scored jobs · `/job N` full detail · `/draft N` outreach notes · `/pause` and `/resume` scheduled scans · `/status` last scan, counts, provider, quota used, errors.
Messages stay short (phone screen). Long text is split, never truncated silently.

## Schedule and uptime
Scans at about 09:00 and 18:00 IST. Push only strong matches (score threshold in config). Any crash or failed scan sends an alert to Telegram. Log to `data/logs/` with rotation; logs never contain secrets.

## Testing
- `pytest` tests for every hard filter, with real-looking sample postings (pass, reject and flag cases).
- Sources are tested against saved sample responses, not live calls.
- Before calling a milestone done: run the tests, run the feature for real once, and show Jez the result.

## Git
Public repo. Commit at the end of each milestone with a clear message. Before every commit, check that `.env`, `data/` and any key-like string are not staged.
