# JobAgent

A personal job-search agent that runs on my laptop and reports to my phone. It pulls remote job postings from public job boards and company career pages, drops the ones that break my hard rules, uses an LLM to score the rest against my real experience, and drafts outreach notes. **It never applies or sends anything. I review every job and click Apply myself.**

> Status: running every day on my own laptop since 9 Dec 2026, for my own job search.

## The problem
Entry-level remote roles open to someone in India with no work authorization elsewhere are rare: in one real scan, 435 of 437 new "remote" postings failed at least one hard rule. Checking boards by hand twice a day took hours, and most of that time went on postings that failed a hard rule (location, seniority, visa, pay floor, night shifts).

## Approach
```
 job boards + company ATS boards
              │  fetch (Himalayas, Remotive, Working Nomads, We Work Remotely, Jobicy,
              │         Real Work From Anywhere, RemoteJobs.org, + 31 company boards on
              │         Greenhouse / Lever / Ashby / SmartRecruiters / Workday)
              ▼
   hard filters in plain code  ──►  reject (reason stored) / flag (needs a human check)
              │  config/criteria.yaml: location, work authorization, level, role type, pay floor, hours, scams
              ▼
   employer-page check (still up? really remote? posted in the last 10 days?)
              │
              ▼
   LLM scoring in batches (Gemini free tier → local Ollama fallback)
              │  only facts from config/experience.md; strict JSON, validated, retried once
              ▼
   SQLite tracker ──► Telegram alerts for strong matches, /draft outreach notes, Excel export
```

### Design decisions
- **Employer page beats job board.** Boards and aggregators relabel jobs (one showed an on-site, 30-day-old job as remote and new). Every board job is re-checked on the employer's own page (ATS APIs, schema.org JobPosting data) before it reaches me; unverifiable jobs are labelled, not trusted.
- **Rules before AI.** Cheap, certain checks run in code first, so the model only sees jobs worth judging. That keeps the free-tier quota for real decisions, and every rejection has a readable reason I can audit from my phone (`/rejects`).
- **Flag, don't guess.** When code can't decide (e.g. location just says "Remote"), the job is flagged for a human check instead of being silently passed or dropped.
- **Quota-aware AI.** Several jobs per request, every score cached by job id, a daily call counter that stops before the provider's limit, and automatic fallback to a local model when the main provider fails or runs out.
- **Structured output with validation.** The model must return JSON in a fixed shape; invalid replies are retried once and then marked failed rather than guessed.
- **Honesty guardrail.** Scoring and drafts may only use claims listed in `config/experience.md`; drafts are checked in code for length (LinkedIn's 200-character invite limit) and placeholder text.
- **Human in the loop.** No auto-apply and no LinkedIn automation, by design. Sites that don't allow automated access (Wellfound, HiringCafe, YC Work at a Startup) are checked by hand, and any job found there can be sent to the agent with `/check` for the same rules and scoring.
- **Only sources that allow it.** Every automated source is a documented public API or RSS feed; no scraping, no bot-protection workarounds.
- **Secure by default.** Keys live only in a git-ignored `.env`, are redacted from logs and alerts, and the Telegram bot only answers one chat id.
- **Finds new companies, then tests them.** `python -m jobagent discover` tries each candidate company's public job board and reports how many jobs are remote, open to India and fit my roles; only companies that pass get added to the scan.
- **Runs unattended.** Long-polling Telegram bot (no public server or tunnel), scheduled scans, crash alerts to the phone, auto-start and auto-restart on Windows.

## The bug that taught me the most
In the first week the agent scored a "remote" ModMed job 65/100 and sent it to my phone. When I opened the company's own page, the job was on-site in Hyderabad and over 30 days old: the agent had trusted the job board's label. I found it, wrote down what the check should be, and we added the employer-page check above, so a board's label is never the final word. Lesson: an AI pipeline is only as good as the checks around it.

## Telegram commands
`/jobs` best matches · `/scan` scan now · `/job <id>` full details · `/check <link>` run any job through the same rules · `/draft <id>` outreach notes · `/people <id>` who to contact at the company · `/recheck` re-verify saved jobs · `/applied`, `/drop`, `/rejects`, `/status`, `/export`, `/pause`, `/resume`

## Tech
Python 3.12 · httpx · python-telegram-bot (long polling + job queue) · Google Gemini API · Ollama · SQLite · openpyxl · pytest (158 tests, no network needed)

## Results
Scans on 9–11 Dec 2026 pulled 3,700–4,100 postings each. On 14 Dec I removed Jobgether, whose "partner company" listings hide the real employer, and scans dropped to about 2,300 postings. I chose fewer listings over listings I can't verify.

One real scan (14 Dec 2026): **2,264 postings fetched, 437 new, 435 rejected by the rules** (each with a stored reason), 2 sent on to AI scoring. That ratio is the point: almost every "remote" posting fails a hard rule, and the agent reads them so I don't have to.

Company discovery run (same day): 427 companies tested, 69 had jobs open to India, 31 had jobs that fit my target roles and were added or shortlisted.

## Run it
See [SETUP.md](SETUP.md).

## How it was built
I designed what it does and how it decides; the code was written with Claude (Anthropic) as my coding partner, milestone by milestone (see [BUILD_PLAN.md](BUILD_PLAN.md)). I set it up, ran it against real job boards, read its outputs and decided what to fix.

Job data comes from the public APIs and RSS feeds of Himalayas, Remotive, Working Nomads, We Work Remotely, Jobicy, Real Work From Anywhere and RemoteJobs.org, and from companies' own public career boards. Each source is credited with a link back, and no job data is republished.
