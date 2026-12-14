# BUILD_PLAN.md — JobAgent v1

## Status (10 Dec 2026)
Running on the laptop since 9 Dec: live scans, Gemini scoring and the Telegram bot work. 141 tests pass.
10 Dec fixes: employer-page check (remote status + posting age read from the employer's own page; ModMed bug),
`/recheck`, reply to unknown commands, catch-up of a missed scan on startup, RSS title clean-up, autostart uses
the .venv, `/people N` referral finder (Hunter free API + free LinkedIn/Google links).
Still open: M0 git init (delete `jobagent/.env.txt` first), M3 second-account test, M4 verdict on drafts, M5 48 h test.

## Status (7 Dec 2026)
At Jez's request, Claude wrote the code for M0–M6 in one go while he was away (84 tests pass, no network needed).
It has **not** run against the live job sites or real keys yet. Jez now verifies each milestone **in order**
using SETUP.md, and must be able to explain each part before ticking it off. Nothing counts as done until his check passes.

- [ ] M0 environment  - [ ] M1 fetch + filters  - [ ] M2 AI scoring  - [ ] M3 Telegram bot
- [ ] M4 drafts + Excel  - [ ] M5 unattended (48 h test)  - [ ] M6 Ollama fallback  - [ ] M7 README results  - [ ] M8 n8n

Deadline for a working unattended agent: **before you leave for Christmas.** That means milestones 0–5 done and tested by about 20 December 2026. Milestones 6–7 can follow.

Rule for every milestone: Claude Code builds it, shows you how to test it, and stops. You test it yourself, then paste the result into the chat for review. Nothing moves forward on "looks fine".

---

## M0 — Setup (½ day)
- Folder `JobAgent` in your user folder, git init, `.venv` (Python 3.12), `requirements.txt`, `.gitignore` (`.env`, `data/`), `.env.example`.
- Copy `config/criteria.yaml` and `config/experience.md` from the project criteria and your confirmed experience.
- **Done when:** `python -m jobagent --version` runs; `git status` shows no `.env` or `data/`.

## M1 — Fetch and hard-filter (no AI) (2–3 days)
- Sources: Himalayas, RemoteOK, Remotive, Working Nomads, plus public ATS boards (Greenhouse, Lever, Ashby, Workable) for companies in `targets.yaml`. Each source returns the same Job shape.
- Hard filters from CLAUDE.md, with a reason stored for every reject and flag.
- Live check on the apply URL; drop anything older than 7 days.
- Save to SQLite; dedupe across sources.
- **Done when:** one command prints "fetched X, passed Y, flagged Z, rejected W" with reasons; filter tests pass; you hand-check 10 rejects and 10 passes and agree with them.

## M2 — AI scoring (1–2 days)
- Gemini scores passed + flagged jobs in batches: score 0–100, fit reasons, gaps, red flags, as validated JSON.
- Cache by job id; daily call counter.
- **Done when:** you read the top 5 and bottom 5 scores and they make sense to you; no job is scored twice; a forced bad response is handled without crashing.

## M3 — Telegram bot (1–2 days)
- Commands: /scan /jobs /job N /draft N (stub until M4) /pause /resume /status.
- Long polling. Only your chat ID gets answers.
- **Done when:** every command works from your phone on mobile data (not home Wi-Fi), and a message from a second Telegram account gets no reply.

## M4 — Outreach drafts + Excel tracker (1–2 days)
- `/draft N`: 3 notes (recruiter/HR, likely hiring manager, team member or senior leader) — a LinkedIn invite version ≤200 characters and a longer message for each. Only confirmed claims.
- Excel export of the tracker; `/export` sends the file to Telegram.
- **Done when:** you'd send 3 drafts as-is or with one small edit; character counts are checked in code.

## M5 — Unattended running (1 day) — must work before you leave
- Scheduled scans ~09:00 and 18:00 IST; push strong matches only.
- Crash/failure alerts to Telegram; rotating logs.
- Task Scheduler starts it at log-on and restarts it if it dies.
- Laptop: sleep = Never when plugged in, lid close = Do nothing, and **pause Windows Update for the holiday** (an update restart leaves the laptop at the login screen and the agent dead until you're back).
- **Done when:** you reboot the laptop, don't touch it, and the next scheduled scan arrives on your phone. Then a 48-hour hands-off test with zero manual fixes.

## M6 — Ollama fallback (1 day, after M5)
- Small local model (3B–8B) as fallback when Gemini fails or hits quota. Expect it to be slow on CPU; fine for a handful of jobs.
- **Done when:** with the Gemini key deliberately broken, a scan still completes and `/status` says it used the fallback.

## M7 — README case study (½ day)
- Problem, approach, architecture diagram, results (real numbers from your own scans), what you'd do next. No secrets, no personal data.
- **Done when:** someone who has never met you can understand what you built and why in 2 minutes.

## M8 — n8n rebuild (after New Year, portfolio piece)
- Decision (6 Dec 2026): Option B — Python version ships first; n8n comes after it runs cleanly over the holidays.
- Rebuild the scheduled scan → filter → score → Telegram alert flow in self-hosted n8n. Alerts only (sending to Telegram needs no webhook); phone commands stay in the Python bot unless a tunnel is added.
- **Done when:** the n8n flow produces the same shortlist as the Python version on the same day's jobs, and the README compares the two approaches.

## M9 — Resume builder (right after M3 works)
- `/resume N`: one-column ATS-friendly Word resume tailored to job N, only confirmed claims, keyword match report, plus drafted answers to application questions.

## M10 — Own chat app + dashboard (January 2027, portfolio piece)
- Decision (9 Dec 2026): Option A — Telegram stays as the remote control over the holidays; a web chat page with a jobs dashboard is built in January.
- **Job insights dashboard Jez can show and post (e.g. LinkedIn):** jobs scanned over time, share rejected by each rule (location, visa, seniority, pay, shift), matches by role family and source, top companies hiring remote India, and the funnel scanned → matched → applied → interviews. Built from JobAgent's own database, so it needs real scans first. Export as images for posts.

---

## Not in v1 (park these)
Auto-apply, LinkedIn anything, email finding (Hunter/Apollo), a web dashboard, multi-user support.
