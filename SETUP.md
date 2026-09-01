# Outreach Pipeline — Setup Guide

One guide, start to finish: what this is, how to get every credential, how to
run it on your Mac, and how to deploy it to Render.

Budget about 45 minutes for a first run-through. The Google step is the
fiddliest; everything else is copy-paste.

---

## 1. What this actually does

```
   Job boards (12 sources)
            │  fetch + strict GTM filter
            ▼
   Companies ──► find domain ──► find HR / CEO+founder / Growth / CTO (enrich.so → careers@)
            │
            ▼
   DeepSeek drafts a personalized email per contact
            │
            ▼
   ┌──────────────────────────────┐
   │  REVIEW QUEUE  (dashboard)   │  ← nothing sends without you clicking Approve
   └──────────────────────────────┘
            │  approve
            ▼
   Gmail API sends as you
            │
            ▼
   Supabase records who was contacted  → never contacted twice
```

Everything found — every company and every contact, sent or not — is also
exportable as one CSV from the dashboard or Companies page (`Export CSV`).
A company with no contact found yet still gets a row with the contact
columns blank, so nothing silently disappears — you can see it was checked
and go find someone yourself.

**The review gate is deliberate.** DeepSeek drafts, you approve, then it sends.
There is no path in this codebase that emails a stranger without a human
clicking Approve first.

Two independent send limits protect your Gmail reputation:
`daily_send_cap` (editable in the dashboard) and `MAX_SENDS_PER_RUN` (env var).

### Files

| Path | What it is |
|---|---|
| `app/main.py` | FastAPI routes + dashboard |
| `app/pipeline.py` | Orchestration: fetch → enrich → draft |
| `app/enrich.py` | Domain + HR/CEO/Growth/CTO discovery (enrich.so only) |
| `app/drafter.py` | DeepSeek email drafting |
| `app/cv_parser.py` | CV upload → auto-fill Settings (PDF/DOCX/TXT) |
| `app/export.py` | Builds the companies+contacts CSV export |
| `app/gmail_client.py` | Gmail API sending |
| `app/sender.py` | Approved-draft sending + caps |
| `app/store.py` | All Supabase reads/writes |
| `scraper/` | Vendored job scraper (12 sources) |
| `supabase_schema.sql` | Database schema — run once |
| `scripts/gmail_auth.py` | One-time Google OAuth → refresh token |
| `scripts/migrate_ats_companies.py` | Push your 7.7k ATS boards to Supabase |
| `scripts/run_pipeline.py` | CLI runner (alternative to the dashboard button) |

---

## 2. Prerequisites

- **Python 3.11 or 3.12.** Your system `python3` is 3.9, which is past end of
  life and makes Google's libraries emit warnings. You already have 3.12 at
  `/opt/homebrew/bin/python3.12` — this guide uses it.
- A Google account you want to send from.
- Accounts: [Supabase](https://supabase.com) (free), [DeepSeek
  Platform](https://platform.deepseek.com), [Render](https://render.com) (for deploy).
- Your existing `ENRICH_API_KEY`.

```bash
cd /Users/lakshaysharma/Downloads/gtm-job-scraper/outreach-pipeline
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

Keep `.env` open — you'll fill it in as you go.

---

## 3. Supabase (database)

1. Go to [supabase.com](https://supabase.com) → **New project**. Any name.
   Pick a region near you. Save the database password it gives you (you won't
   need it here, but don't lose it).
2. Wait ~2 minutes for provisioning.
3. Left sidebar → **SQL Editor** → **New query**. Open `supabase_schema.sql`
   from this folder, paste the whole thing in, click **Run**. It creates 7
   tables and a view. Safe to re-run.
4. Left sidebar → **Project Settings** (gear) → **API**. Copy two values:

   | Supabase field | Goes in `.env` as |
   |---|---|
   | Project URL | `SUPABASE_URL` |
   | `service_role` key (click "Reveal") | `SUPABASE_SERVICE_KEY` |

> **Use `service_role`, not `anon`.** This is a server-side app that needs to
> bypass row-level security. The service_role key must never reach a browser —
> this app only ever uses it backend-side. Don't paste it anywhere public.

### Load your existing ATS company list

You already have ~7,745 verified Greenhouse/Lever/Ashby boards in the
personal-use scraper. Render's disk is wiped on every deploy, so that cache has
to live in Postgres:

```bash
.venv/bin/python scripts/migrate_ats_companies.py ../personal-use/data/jobs.db
```

Expect `Supabase now tracks 7745 ATS boards.` Without this the pipeline still
works, it just only sees the 6 no-slug sources (RemoteOK, WWR, HN, Remotive,
Jobicy, newsletters) instead of also polling per-company boards.

---

## 4. DeepSeek API key (drafting)

1. [platform.deepseek.com](https://platform.deepseek.com) → **API keys** →
   **Create new API key**. Copy it (shown once).
2. Put it in `.env` as `DEEPSEEK_API_KEY`.
3. Add credit under **Billing** if the account is new — DeepSeek is prepay,
   like most LLM APIs.

Model is `deepseek-chat` by default (`DEEPSEEK_MODEL` in `.env` if you want
to change it). DeepSeek's per-token pricing is a small fraction of Claude's —
check current rates at
[platform.deepseek.com/api-docs/pricing](https://platform.deepseek.com/api-docs/pricing),
but expect drafting 100 emails to cost cents, not dollars.

`app/drafter.py` uses the `openai` Python SDK pointed at DeepSeek's endpoint
(`base_url="https://api.deepseek.com"`) — DeepSeek's API is intentionally
OpenAI-compatible, so no DeepSeek-specific SDK is needed.

---

## 5. Google Cloud + Gmail (sending) — the fiddly one

You're creating an OAuth client so the app can send mail **as you**. Scope is
`gmail.send` only: it can send, it cannot read your inbox.

### 5a. Create the project and enable the API

1. [console.cloud.google.com](https://console.cloud.google.com) → project
   dropdown (top left) → **New Project**. Name it `outreach-pipeline` → Create.
2. Make sure that project is selected in the dropdown.
3. Search bar → **Gmail API** → **Enable**.

### 5b. Configure the consent screen

4. Left menu → **APIs & Services** → **OAuth consent screen**.
5. User type: **External** → Create.
   (*"External" just means not a Workspace-internal app. It stays private to
   you unless you publish it.*)
6. Fill only the required fields: App name (`Outreach Pipeline`), your email
   for both support and developer contact. **Save and Continue**.
7. **Scopes** screen → **Add or Remove Scopes** → search `gmail.send` → tick
   `.../auth/gmail.send` → Update → **Save and Continue**.
8. **Test users** → **Add Users** → enter your own Gmail address → Save.

   > This step is essential. While the app is in "Testing" mode, only listed
   > test users can authorize it. Skip it and step 5d fails with `access_denied`.

9. **Save and Continue** → **Back to Dashboard**.

### 5c. Create the OAuth client

10. **APIs & Services** → **Credentials** → **Create Credentials** →
    **OAuth client ID**.
11. Application type: **Desktop app**. Name it anything → **Create**.

    > Desktop app is correct even though this deploys as a web service. The
    > browser consent happens once, locally, on your Mac. The server only ever
    > uses the resulting refresh token — it never runs a browser flow.

12. **Download JSON**. Save it into this folder as `client_secret.json`
    (already gitignored).

### 5d. Get your refresh token

```bash
.venv/bin/python scripts/gmail_auth.py client_secret.json
```

A browser opens. Pick your Google account. You'll see **"Google hasn't verified
this app"** — that's expected for a personal app in Testing mode. Click
**Advanced** → **Go to Outreach Pipeline (unsafe)** → **Continue** → **Allow**.

The script prints three lines. Paste all three into `.env`, and add your address:

```
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
GOOGLE_REFRESH_TOKEN=...
SENDER_EMAIL=you@gmail.com
```

> Refresh tokens for apps in **Testing** mode expire after **7 days**. Once
> you're happy with it, go back to the OAuth consent screen and click
> **Publish App** — tokens then stop expiring. You don't need Google
> verification for a personal-use app with only your own account.

---

## 6. Remaining `.env` values

```bash
# your existing keys
ENRICH_API_KEY=...

# dashboard login
DASHBOARD_PASSWORD=pick-something-long

# cookie signing — generate a real one:
#   .venv/bin/python -c "import secrets;print(secrets.token_hex(32))"
SESSION_SECRET=...
```

If `DASHBOARD_PASSWORD` is empty the dashboard is open with no login. Fine on
localhost, **never** on a public Render URL.

---

## 7. Run it on your Mac

```bash
./start.sh
```

This is the one command to remember from here on — it creates the venv if
it's missing, confirms `.env` exists, starts the server, and opens your
browser to it automatically. Run it again anytime and it either launches
fresh or, if the app's already up, just opens the existing tab instead of
starting a duplicate.

(Equivalent manual command, if you want the reload log inline in the same
terminal instead of backgrounded: `.venv/bin/uvicorn app.main:app --reload --port 8000`)

Open <http://127.0.0.1:8000>.

If something's missing you get a clear "Configuration missing" page naming the
variable, not a stack trace.

**First-run order:**

1. **Settings tab** → either upload your resume (PDF/DOCX/TXT) under "Fill
   from a CV" and let DeepSeek extract your name, headline, and background —
   or fill those in by hand. Either way, review what's in the form before
   clicking **Save**; the CV upload only pre-fills the fields, it doesn't
   save anything on its own.

   > This is the ceiling on what DeepSeek can say about you. It is instructed
   > never to invent experience, so a thin profile produces a thin email, and
   > the CV extraction is instructed the same way — it summarizes what's in
   > your resume, it doesn't embellish it. Paste/upload real detail — roles,
   > what you built, tools, results.

2. **Dashboard** → set "New companies to enrich" to `5` for a first test →
   **Run now**. Watch the live log. First run takes a few minutes (it polls
   7.7k ATS boards).

3. **Review Queue** → read what DeepSeek wrote. Edit the subject/body inline if
   you want. **Approve** the good ones, **Reject** the rest.

4. Approved drafts get a **Send this one now** button, or use **Send all
   approved** at the top.

**Send a test to yourself first.** Before approving anything real, manually
change one contact's email to your own address in the Supabase table editor,
approve that draft, send it, and confirm it arrives and looks right.

CLI alternative to the Run button:

```bash
.venv/bin/python scripts/run_pipeline.py --limit 10
.venv/bin/python scripts/run_pipeline.py --fetch-only   # spends no credits
```

---

## 8. Deploy to Render

### 8a. Get the code into a Git repo

The parent folder has your personal data in it, so publish **only this
subfolder**:

```bash
cd /Users/lakshaysharma/Downloads/gtm-job-scraper/outreach-pipeline
git init
git add .
git commit -m "Outreach pipeline"
```

Check nothing secret got staged before you push:

```bash
git status --short
grep -rn "sk-ant\|service_role\|GOCSPX" . --include="*.py" --include="*.yaml" 2>/dev/null || echo "clean"
```

`.env` and `client_secret.json` are gitignored — confirm they do **not** appear
in `git status`. Then create a **private** repo on GitHub and push:

```bash
git remote add origin https://github.com/YOUR-USERNAME/outreach-pipeline.git
git branch -M main
git push -u origin main
```

### 8b. Create the Render service

1. [render.com](https://render.com) → **New** → **Web Service** → connect your
   GitHub → pick the repo.
2. Settings:

   | Field | Value |
   |---|---|
   | Runtime | Python 3 |
   | Build Command | `pip install -r requirements.txt` |
   | Start Command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1` |
   | Health Check Path | `/health` |
   | Instance Type | **Starter** ($7/mo) |

   > Keep `--workers 1`. The live run log lives in process memory, so a second
   > worker would serve a different, empty view of the same run.

   > Use Starter, not Free. Free instances sleep after 15 minutes of inactivity
   > and would kill a pipeline run mid-flight.

3. **Environment** tab → add every variable from your `.env`:

   `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL`,
   `ENRICH_API_KEY`, `GOOGLE_CLIENT_ID`,
   `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`, `SENDER_EMAIL`,
   `DASHBOARD_PASSWORD`, `SESSION_SECRET`, `MAX_SENDS_PER_RUN`,
   `MAX_CONTACTS_PER_COMPANY`, and `PYTHON_VERSION=3.11.9`.

4. **Create Web Service**. First build takes ~3 minutes.

Alternatively, since `render.yaml` is in the repo: **New** → **Blueprint** →
select the repo, and Render reads the config, prompting for each secret.

### 8c. After deploy

Visit your `https://<name>.onrender.com` URL — you should get the login page.
**If you see the dashboard without logging in, `DASHBOARD_PASSWORD` didn't get
set.** Fix that before doing anything else; the app can send email as you.

Your local `.env` and the Render environment are independent. Change a key in
one, change it in the other.

---

## 9. Day-to-day use

1. Open the dashboard, click **Run now** (or run the CLI script).
2. Go to **Review Queue**, read every draft, edit anything that's off.
3. Approve the good ones, reject the rest.
4. **Send all approved** — capped by your daily limit.
5. **Companies** tab shows who's been contacted. `outreach_state` prevents
   anyone being emailed twice.

Start with a low daily cap (10–15). A brand-new sending pattern of 50 cold
emails a day is exactly what trips spam filters.

---

## 10. Troubleshooting

| Symptom | Fix |
|---|---|
| "Configuration missing" page | It names the missing variable. Set it in `.env` (local) or Render → Environment, then restart. |
| `access_denied` during `gmail_auth.py` | Your address isn't in **Test users** on the OAuth consent screen (step 5b.8). |
| No refresh token printed | Google only issues one on first consent. Revoke at [myaccount.google.com/permissions](https://myaccount.google.com/permissions), re-run. |
| Gmail worked, now `invalid_grant` | Testing-mode refresh tokens die after 7 days. **Publish App** on the consent screen, then re-run `gmail_auth.py`. |
| Dashboard says Gmail not connected | Normal until step 5 is done. Fetch/enrich/draft all still work. |
| "no candidate profile saved yet" | Fill in **Settings** → Background. Drafting is skipped without it. |
| 0 jobs fetched | Run `scripts/migrate_ats_companies.py`, and check the Supabase keys are the service_role pair. |
| Drafts created but all contacts are `careers@` | Normal for small companies with no named person in enrich.so. Those are role inboxes, still worth sending to, but lower priority. |
| Render deploy fails on build | Set `PYTHON_VERSION=3.11.9` in Environment. |
| Render service sleeps mid-run | You're on Free. Upgrade to Starter. |

### Cost per full run (25 new companies)

| Item | Approx |
|---|---|
| enrich.so search + reveal | 25 searches, up to 75 reveals |
| DeepSeek drafting | a few cents for 25 drafts |
| Render | $7/mo flat |
| Supabase | free tier is plenty |

Fetching jobs is free. Enrichment is the only step that meaningfully spends
credits — that's why "New companies to enrich" is capped per run.

---

## 11. Security notes

- `.env` and `client_secret.json` are gitignored. Keep them that way.
- The `service_role` Supabase key bypasses row-level security. Backend only.
- The Gmail refresh token can send mail as you until revoked
  ([myaccount.google.com/permissions](https://myaccount.google.com/permissions)).
- Always set `DASHBOARD_PASSWORD` before exposing the app publicly.
- Scraped job descriptions are passed to DeepSeek as untrusted data inside
  explicit delimiters, and the system prompt tells it never to follow
  instructions found in them. That's a deliberate prompt-injection guard —
  don't remove it if you edit `drafter.py`.
