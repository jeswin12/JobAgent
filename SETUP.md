# SETUP: get JobAgent running on your laptop

Do these in order. Each milestone ends with a check. Don't move on until the check passes.
When something breaks, paste the error into the JobAgent chat.

All commands go in **PowerShell**, inside `C:\Users\jeswi\JobAgent`. JobAgent uses Python 3.12 in a `.venv` folder (no conda).

---

## Milestone 0: environment (10 min)

```
cd %USERPROFILE%\JobAgent
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m jobagent --version
.venv\Scripts\python -m pytest -q
```

✅ **Check:** the version prints `JobAgent 0.1.0` and the tests end with `141 passed`.

Then start git (the folder becomes your GitHub repo later):
```
git init
git add .
git status
```
✅ **Check:** `git status` does **not** list `.env` or `data/`. Then: `git commit -m "JobAgent v0.1: fetch, filter, score, Telegram bot"`

---

## Milestone 1: fetch and hard filters (no AI, no keys needed)

```
python -m jobagent scan
python -m jobagent rejects
```

✅ **Check:**
- It prints `fetched X, new Y` plus passed / flagged / rejected counts.
- Any source listed under "Sources that failed" → paste the error into the chat.
- Read 10 rejects from `rejects`. Do you agree with each reason? If a good job was rejected, tell the chat the job and the reason. The fix is usually one line in `config/criteria.yaml`.
- Run `python -m jobagent export`, open the Excel file it prints, and look at 10 jobs that passed.

---

## Keys (do once, 10 min)

1. `copy .env.example .env`, then `notepad .env`
2. **Telegram:** in Telegram, message **@BotFather** → `/newbot` → name "Jez Job Agent" → a username ending in `bot`. Paste the token after `TELEGRAM_BOT_TOKEN=`.
3. **Gemini:** aistudio.google.com → Get API key → paste after `GEMINI_API_KEY=`.
4. **Check your real Gemini limit:** in AI Studio, open the rate-limit page for your project and find the requests-per-day for the model in `GEMINI_MODEL`. Set `GEMINI_DAILY_LIMIT` a little below it. If that model isn't offered on your free tier, pick a Flash or Flash-Lite model that is, and put its exact name in `GEMINI_MODEL`.
5. Save. Never paste these keys into any chat, and never commit `.env`.

---

## Milestone 2: AI scoring

```
python -m jobagent check-ai
python -m jobagent scan --ai
python -m jobagent top
```

✅ **Check:**
- `check-ai` says `gemini: OK` (`ollama: FAILED` is fine until Milestone 6).
- Read the top 5 and bottom 5 in the Excel export (`python -m jobagent export`). Do the scores make sense to you?
- Run `scan --ai` again: it should score 0 new jobs (nothing is scored twice).

---

## Milestone 3: Telegram bot

1. Open your bot in Telegram and send it `hi`.
2. `python -m jobagent whoami` → copy **your** chat id into `TELEGRAM_ALLOWED_CHAT_ID` in `.env`.
3. `python -m jobagent` → your phone gets "🟢 JobAgent started".

✅ **Check (phone on mobile data, not home Wi-Fi):** `/status`, `/scan`, `/jobs`, `/job N`, `/rejects`, `/pause`, `/resume` all answer. Ask a friend to message your bot: they must get **no reply**.

Stop it with `Ctrl+C`.

---

## Milestone 4: drafts and tracker

From your phone: `/draft N` on a real match, then `/export`.

✅ **Check:** would you send the 3 drafts with at most one small edit? Every invite shows `(xx/200)` under 200. The Excel file arrives in Telegram.

---

## Milestone 5: running unattended (must pass before you travel)

In **PowerShell**, inside `%USERPROFILE%\JobAgent`:
```
powershell -ExecutionPolicy Bypass -File scripts\laptop_always_on.ps1
powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
Start-ScheduledTask -TaskName JobAgent
```
Then by hand: **Settings → Windows Update → Pause updates** for long enough to cover your whole trip.

A black "JobAgent" window opens: minimise it, don't close it. If it ever crashes, it restarts by itself after 60 seconds.

✅ **Check:**
1. Restart the laptop, log in, touch nothing. "🟢 JobAgent started" arrives on your phone.
2. The next 09:00 or 18:00 scan arrives without you doing anything.
3. **48-hour test:** leave it alone for 2 days. Zero manual fixes allowed. If you had to touch it, it's not ready.

⚠️ After a restart, JobAgent only runs once you **log in**. That's why pausing Windows Update matters: an update restart would leave it stopped at the login screen until you're home.

---

## Milestone 6: offline fallback (after Milestone 5)

1. Install Ollama from ollama.com, then in PowerShell: `ollama pull llama3.2:3b`
2. `python -m jobagent check-ai` → both say OK.
3. Test: put a wrong `GEMINI_API_KEY` in `.env`, run `python -m jobagent scan --ai`. It should still score, using Ollama (slow is fine). Put the real key back.

---

## Push to GitHub

Create an empty **public** repo `jobagent` on GitHub, then:
```
git branch -M main
git remote add origin https://github.com/jeswin12/jobagent.git
git status
git push -u origin main
```
Check `git status` again first: `.env` and `data/` must never appear.

---

## Everyday use

| Phone command | What it does |
|---|---|
| `/jobs` | top matches |
| `/job N` | full detail, what to ask in the first screen, links |
| `/check LINK` | score a job you found yourself (Wellfound, HiringCafe, YC…). If the site blocks reading, send `/check` + the pasted job text |
| `/draft N` | 3 outreach notes (recruiter, hiring manager, team member) |
| `/people N` | People at that company to ask for a referral: peers first, HR last, with emails from Hunter if found, plus free LinkedIn/Google links. `/people N new` searches again; `/people N company.com` uses that website |
| `/applied N` / `/drop N` | update the tracker |
| `/rejects` | audit the filter |
| `/recheck` | re-check your open jobs on the employers' own pages (remote? posted in the last week? still open?) |
| `/status` | health, quota left, last scan |
| `/pause` / `/resume` | stop or restart scheduled scans |

Change rules in `config/criteria.yaml`, your facts in `config/experience.md`, and companies in `config/targets.yaml`. Restart JobAgent after editing them.

## Referral contacts (/people N)

1. Make a free account at hunter.io with your Gmail. Open the API page in your Hunter dashboard and copy the key.
2. Put it in `.env`: `HUNTER_API_KEY=your-key`. Never paste it into a chat.
3. Restart the bot. In Telegram: `/people N` for a job number.

✅ **Check:** the first `/people` lists named people with emails. Then look at your Hunter dashboard and confirm the search used 1 credit, not 10. If it used 10, set `HUNTER_MONTHLY_LIMIT` to what is left divided by 10.
Without a key, `/people N` still sends free LinkedIn and Google search links.

## Employer-page check (added 10 Dec 2026)

Job boards relabel jobs. ModMed #4127 was "remote, posted yesterday" on Jobgether but "On-site Hyderabad, 30+ days" on ModMed's own page.
Every new job from a board is now checked on the **employer's own page** before it reaches you:
- The agent follows the board's apply link, or an ATS link inside the board page, or searches the company's public Lever / Ashby / Greenhouse / SmartRecruiters board by job title. Workday links are read through Workday's public job data.
- Employer says **Hybrid or On-site**, or the employer's date is **older than 7 days** → rejected (you'll see it in `/rejects`).
- Employer page found but vague (office address only, "3 days a week in the office" in the text) → flagged 🟡.
- Employer page not found → the alert says **⚠️ NOT verified**: open their careers page yourself before applying.
- Jobgether "partner company" posts hide the real employer → always flagged: find out who it is and confirm it isn't Canadian.

✅ **Check:** send `/recheck`. Jobs stored before this fix are re-checked and any that break the rules are listed as removed.
If the bot is started after 09:00 or 18:00 and that scan didn't run, it now runs it one minute after starting.
Typing `/4082` or `4082` now gets "Did you mean /job 4082?" instead of silence.

## More sources (added 14 Dec 2026)

- New job board: **RemoteJobs.org** (free API, remote jobs whose hiring location includes India).
- New careers-page systems: **SmartRecruiters, Breezy, Recruitee, Workday** (big companies) and **Amazon**.
- Jobgether's "partner companies" board was removed (hidden employer). Jobgether jobs that name the employer stay.

Test ~86 candidate companies (AI, remote-first, EdTech, big names) from `config/candidates.yaml`:
```
.venv\Scripts\python -m jobagent discover
```
✅ = has jobs open to India, ➖ = board works but nothing for India today, ❌ = board not found. Takes 10–20 minutes.
Then keep the ✅ ones:
```
.venv\Scripts\python -m jobagent discover --add
```
Check one company any time: `.venv\Scripts\python -m jobagent discover "Hugging Face"`.
Check that every board in targets.yaml still works: `.venv\Scripts\python -m jobagent test-targets`.

