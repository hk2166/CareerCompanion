# Job Outreach Pipeline — Setup Guide

One guide, start to finish: what this is, how to get every credential, how to
run it on your Mac, and how to deploy it to Render.

Budget about 45 minutes for a first run-through. The Google step is the
fiddliest; everything else is copy-paste.

---

## 1. What this actually does

```
   Job boards (12 sources)
            │  fetch + early-career engineering filter, tag resume track
            ▼
   Companies ──► find domain ──► find CEO / CTO / HR  (enrich.so → Prospeo → careers@)
            │
            ▼
   DeepSeek drafts a personalized email per contact, from the resume that fits the role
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
| `app/enrich.py` | Domain + CEO/CTO/HR discovery (enrich.so, Prospeo) |
| `app/drafter.py` | DeepSeek email drafting |
| `app/cv_parser.py` | CV upload → auto-fill Settings (PDF/DOCX/TXT) |
| `app/gmail_client.py` | Gmail API sending |
| `app/sender.py` | Approved-draft sending + caps |
| `app/store.py` | All Supabase reads/writes |
| `app/profiles.py` | Your five per-role resume profiles (dev / AI-ML / data / robotics / startup) |
| `scraper/` | Job scraper (12 sources) + early-career engineering filter |
| `scraper/keywords.py` | What counts as a match — tune targeting here |
| `supabase_schema.sql` | Database schema — run once |
| `scripts/gmail_auth.py` | One-time Google OAuth → refresh token |
| `scripts/add_ats_companies.py` | Add & verify ATS boards to poll (Greenhouse/Lever/…) |
| `scripts/run_pipeline.py` | CLI runner (alternative to the dashboard button) |

---

## 2. Prerequisites

- **Python 3.11 or 3.12** (you have 3.12 at `/opt/homebrew/bin/python3.12`).
  Avoid the macOS system `python3` — it's older and makes Google's libraries
  emit warnings.
- A Google account you want to send from.
- Accounts: [Supabase](https://supabase.com) (free), [DeepSeek
  Platform](https://platform.deepseek.com), [Render](https://render.com) (for deploy).
- Your existing `ENRICH_API_KEY` and `PROSPEO_API_KEY`.

```bash
cd /Users/hemant/Desktop/personal/scraper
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
   tables and a view. Safe to re-run: on an existing install it only adds
   what's missing.
4. Left sidebar → **Project Settings** (gear) → **API**. Copy two values:

   | Supabase field | Goes in `.env` as |
   |---|---|
   | Project URL | `SUPABASE_URL` (or `NEXT_PUBLIC_SUPABASE_URL` — both are accepted) |
   | `service_role` key (click "Reveal") | `SUPABASE_SERVICE_KEY` |

> **Use `service_role`, not `anon`.** This is a server-side app that needs to
> bypass row-level security. The service_role key must never reach a browser —
> this app only ever uses it backend-side. Don't paste it anywhere public.

### (Optional) Add ATS company boards to poll

Out of the box the pipeline polls 6 always-on job boards (RemoteOK,
WeWorkRemotely, Hacker News "who is hiring", Remotive, Jobicy, newsletters).
That already works with zero extra setup.

On top of that, it can poll individual companies' ATS boards (Greenhouse,
Lever, Ashby, Workable, SmartRecruiters, Breezy) if you tell it which ones.
This is optional but worth it — ATS boards are where most startup/AI roles
actually get posted. Add them with `scripts/add_ats_companies.py`, giving it a
`platform:slug` list (the slug is the company id in a board URL, e.g.
`boards.greenhouse.io/SLUG`, `jobs.lever.co/SLUG`, `jobs.ashbyhq.com/SLUG`):

```bash
.venv/bin/python scripts/add_ats_companies.py greenhouse:stripe lever:ramp ashby:openai
# or from a file, one "platform,slug" per line:
.venv/bin/python scripts/add_ats_companies.py boards.txt
```

It verifies each board is live before saving and is safe to re-run. Build the
list over time as you spot companies you'd apply to.

> If you ever have a bulk SQLite cache of boards from another tool, there's
> also `scripts/migrate_ats_companies.py path/to/jobs.db`.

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

> **Shortcut:** paste `scripts/gcp_setup.sh` into Google Cloud Shell and run
> `bash gcp_setup.sh`. It creates the project, enables the API, walks you
> through the console steps below with direct links, and prints the three
> `GOOGLE_*` values at the end.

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
PROSPEO_API_KEY=...
```

The dashboard has no login. Fine on localhost, **never** on a public URL —
anyone who can reach it can send email as you.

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

1. **Settings tab (optional).** Drafting already writes from your five
   per-role resumes in `app/profiles.py`, picking the one that fits each job,
   so you can skip this and go straight to a run. Use Settings only to override
   your name/headline, add extra background the resumes don't cover, set tone,
   or change the daily send cap. (The "Fill from a CV" upload still works if
   you'd rather drive a single profile from one file — it only pre-fills the
   form, nothing saves until you click **Save**.)

   > DeepSeek never invents experience: it writes only from your resume
   > profiles plus anything you add here.

2. **Dashboard** → set "New companies to enrich" to `5` for a first test →
   **Run now**. Watch the live log. A first run takes a few minutes (longer if
   you've added a lot of ATS boards to poll).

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

This folder is already a git repo. It contains your resumes
(`resume_assets/`), so the GitHub repo **must be private**. `.env` and
`client_secret.json` are gitignored; your resume PDFs are not, so they will be
committed — which is fine for a private repo, and a private repo is what you
want here.

```bash
cd /Users/hemant/Desktop/personal/scraper
git add .
git commit -m "Retarget to early-career engineering roles"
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
   `ENRICH_API_KEY`, `PROSPEO_API_KEY`, `GOOGLE_CLIENT_ID`,
   `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`, `SENDER_EMAIL`,
   `LOCATION_MODE`, `MAX_SENDS_PER_RUN`, `MAX_CONTACTS_PER_COMPANY`, and
   `PYTHON_VERSION=3.11.9`.

4. **Create Web Service**. First build takes ~3 minutes.

Alternatively, since `render.yaml` is in the repo: **New** → **Blueprint** →
select the repo, and Render reads the config, prompting for each secret.

### 8c. After deploy

**The dashboard has no login**, so a public `https://<name>.onrender.com` URL
lets anyone send email as you. Put it behind access control (or don't deploy
it publicly) before sharing the URL with anyone.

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
| Wrong resume/framing on an email | Each job is tagged with a resume track (`role_category`). Tune the matching in `scraper/keywords.py` and the profile text in `app/profiles.py`. |
| 0 jobs fetched | The 6 default boards should always return some — check the Supabase keys are the `service_role` pair. Add company ATS boards with `scripts/add_ats_companies.py` to widen coverage. |
| Jobs fetched but 0 matched | The filter is deliberately strict (early-career engineering only). Loosen or add terms in `scraper/keywords.py`, then run `python3 -m pytest -q`. |
| Drafts created but all contacts are `careers@` | Normal for small companies with no named person in enrich.so. Those are role inboxes, still worth sending to, but lower priority. |
| Render deploy fails on build | Set `PYTHON_VERSION=3.11.9` in Environment. |
| Render service sleeps mid-run | You're on Free. Upgrade to Starter. |

### Cost per full run (25 new companies)

| Item | Approx |
|---|---|
| enrich.so search + reveal | 25 searches, up to 75 reveals |
| Prospeo (fallback only) | a handful of lookups |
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
- The dashboard has no login — don't expose it on a public URL.
- Scraped job descriptions are passed to DeepSeek as untrusted data inside
  explicit delimiters, and the system prompt tells it never to follow
  instructions found in them. That's a deliberate prompt-injection guard —
  don't remove it if you edit `drafter.py`.
