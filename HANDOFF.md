# Handoff: set up CareerCompanion on this machine

For the Claude (or other coding agent) helping the person who received this
folder. Read all of this before running anything.

## What this is

CareerCompanion is a local job-outreach app (FastAPI dashboard, runs on
`http://127.0.0.1:8000`). It scrapes job boards, finds contacts at matching
companies, has an AI draft a cold email from the user's CV, and sends it from
the user's own Gmail **only after the user approves each draft**.

This copy came with the sender's API keys already in `.env`:

- **Pre-filled, don't change:** `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY` (+ models)
  for drafting and CV parsing; `ENRICH_API_KEY`, `PROSPEO_API_KEY` for contacts.
- **The user provides:** their Gmail address + a Gmail App Password, and their CV.
- **Storage:** local JSON files under `data/db/`. No Supabase, no database to set up.

Done means: `./start.sh` serves the dashboard, Gmail shows as connected, and
the user's CV profile is saved in Settings.

## Rules for you

- **Never print, cat, echo or log `.env` values**, and never ask the user to
  paste a password or key into the chat. To check a key exists, test that its
  value is non-empty without showing it, e.g.
  `grep -c '^GMAIL_APP_PASSWORD=.' .env`.
- **Don't edit or replace the pre-filled API keys** and don't add Supabase
  values. If an AI or Enrich key is rejected, tell the user to contact the
  person who sent them the folder.
- **Never send email yourself**, and don't click Approve, Send or "Send all approved"
  in the dashboard. Sending is the user's decision.
- `setup.sh` is interactive with hidden password prompts. **The user runs it
  in their own terminal**, not you. In Claude Code they can type
  `! ./setup.sh` so it runs in the session with them typing the answers.
- Supported: macOS or Linux, Python **3.11 or 3.12** (not 3.13+). Windows is
  not supported; on Windows use WSL.

## Steps

1. **Python.** Check for 3.11/3.12: `python3.12 --version || python3.11 --version`.
   If neither exists: macOS `brew install python@3.12`; Ubuntu/Debian
   `sudo apt install python3.12 python3.12-venv`. (Ask before installing.)

2. **Permissions** (zips can drop the executable bit):
   `chmod +x setup.sh start.sh`

3. **Have the user run `./setup.sh`.** Tell them what to expect:
   - Step 0, "older copy": press **Enter** to skip.
   - Steps 1-2: it builds `.venv` and installs packages on its own.
   - Step 3, AI keys: shows **already set**. Nothing to do.
   - Step 4 confirms local storage automatically.
   - Step 5, contacts: shows **already set**.
   - Step 6, Gmail: enter the Gmail address, choose **[1] App password**.
     The account needs 2-Step Verification on
     (https://myaccount.google.com/signinoptions/twosv), then create an app
     password at https://myaccount.google.com/apppasswords and paste it at
     the hidden prompt. Setup logs in to check it (nothing is sent).
     If Google won't offer app passwords (some work/school accounts), see
     option [2] in `SETUP.md` step 6.

   It's safe to re-run; finished steps are skipped and set values are kept.

4. **Verify** (no secrets printed, nothing sent):
   ```bash
   .venv/bin/python scripts/check_gmail.py     # expect "ok: ..."
   .venv/bin/python -m pytest -q               # all should pass
   ```

5. **Start it:** `./start.sh` and open http://127.0.0.1:8000
   (`PORT=8001 ./start.sh` if 8000 is taken). Ctrl-C stops it.

6. **CV.** The dashboard says "Start here: upload your CV in Settings".
   The user uploads a PDF/DOCX/TXT, checks the extracted fields, adds anything
   missing, and clicks **Save**. Nothing is drafted until this is saved, and
   nothing is sent without a resume to attach.

## First run (guide the user, let them click)

- Dashboard: set "New companies to enrich" to `5`, click **Run now**, and watch the log.
- Review queue: read each draft and Approve or Reject it.
- Send two or three one at a time, and check Gmail's **Sent** folder before
  using "Send all approved". Keep volume low at first (about 10/day for the first two weeks);
  the daily cap is in Settings.
- More job sources: `.venv/bin/python scripts/add_ats_companies.py greenhouse:stripe lever:ramp`
  (slug = the company id in the board URL).

## If something goes wrong

`SETUP.md` has a troubleshooting table. The common ones:

| Symptom | Fix |
|---|---|
| "No Python 3.11 or 3.12 found" | Install one (step 1), re-run `./setup.sh`. |
| "Gmail rejected the App Password" | 2-Step Verification on? Make a new app password, re-run `./setup.sh`. |
| "Configuration missing" page | It names what's missing; fix via `./setup.sh`, restart `./start.sh`. |
| A key in `.env` seems ignored | The same variable is exported in the shell and wins; unset it. |
| AI or Enrich errors (401, billing, quota) | The shared keys hit a limit. The user asks the sender. Don't swap in other keys unless the user wants to use their own. |
| 0 jobs matched | Filter targets early-career engineering roles; tune `scraper/keywords.py`. |
