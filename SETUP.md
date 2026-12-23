# CareerCompanion: setup guide

CareerCompanion finds early-career engineering jobs, works out who to write to
at each company, drafts an email from your CV, and sends it from your Gmail
**after you approve it** in a dashboard on your own machine.

```
fetch jobs -> find CEO / CTO / HR -> AI drafts from your CV -> YOU APPROVE -> Gmail sends
```

It runs on macOS or Linux (not Windows). Setup takes about 15 minutes, most of
it getting keys.

## The short version

From this folder, in Terminal:

```bash
./setup.sh     # once: walks you through everything below
./start.sh     # every time: starts the app and opens your browser
```

Then upload your CV in **Settings**; the dashboard links to it.

`setup.sh` is safe to run again at any time. Finished steps are skipped, and a
real value already in `.env` is never overwritten (edit `.env` to change one;
setup only clears a placeholder or leftover OAuth
values, and only on purpose).
Keys and passwords are typed hidden and never printed back. If you stop
halfway, or press Ctrl-C, run it again to pick up where you left off.

---

## What setup.sh asks, step by step

### Step 0: an older copy (optional)

*"Updating from an older copy? Drag its folder here, or press Enter."*

If you used CareerCompanion before, drag the old folder into the Terminal
window and press Enter. It copies `.env` (your keys), `data/` (jobs, contacts
and **sent history**, so nobody is emailed twice), `profile/` (your CV and
saved resume), and any `client_secret*.json`. If one of those already exists here, it asks
**Replace yours? [y/N]**; when you say yes, yours is moved to
`.setup-backup/<date>/` rather than deleted.

First time? Just press Enter.

### Step 1: Python 3.11 or 3.12

Nothing to answer unless it's missing. It looks for Python 3.11 or 3.12 (other
versions aren't tested). If there's none:

- **Mac with Homebrew:** it offers to run `brew install python@3.12`.
- **Mac without Homebrew:** install from
  [python.org/downloads/macos](https://www.python.org/downloads/macos/), then
  run `./setup.sh` again.
- **Debian / Ubuntu:** `sudo apt install python3.12 python3.12-venv`, then run
  it again.

### Step 2: packages

Creates `.venv` in this folder and installs `requirements.txt` into it. A few
minutes the first time; it needs an internet connection.

### Step 3: AI keys (at least one)

The AI writes your emails and reads your CV. It asks for three keys; press
Enter to skip any, but you need at least one. When a provider fails (bad key,
no credit, rate limit, outage) the next one with a key takes over, in the
order set by `LLM_ORDER` (default `anthropic,openai,deepseek`).

| Provider | Where to get a key | `.env` name |
|---|---|---|
| Claude (Anthropic) | [console.anthropic.com/settings/keys](https://console.anthropic.com/settings/keys) | `ANTHROPIC_API_KEY` |
| OpenAI | [platform.openai.com/api-keys](https://platform.openai.com/api-keys) | `OPENAI_API_KEY` |
| DeepSeek | [platform.deepseek.com/api_keys](https://platform.deepseek.com/api_keys) | `DEEPSEEK_API_KEY` |

All three are prepaid: add a little credit under Billing on a new account.
To add another AI provider later, edit `.env`.

A key you already export in your shell (in `~/.zshrc` or `~/.bashrc`, say)
counts: setup says it found it there and doesn't ask. A key exported in the
shell also wins over the same key in `.env` when the app starts.

### Step 4 · Local storage

Setup confirms the local store automatically. The app reads jobs, contacts,
drafts and send history from DATA_DIR/db (normally data/db). Existing hosted
database and login variables are ignored. No cloud history is imported. If you
previously sent from another installation, check Gmail Sent before approving.
Back up data/ and profile/ together.

### Step 5: contacts (enrich.so, and optionally Prospeo)

- **enrich.so** (`ENRICH_API_KEY`, from [enrich.so](https://enrich.so)) finds
  the CEO / CTO / HR person at each company, and checks every address before
  an email goes to it. **Without it nothing can be sent**: setup warns you if
  you skip it.
- **Prospeo** (`PROSPEO_API_KEY`, from [prospeo.io](https://prospeo.io)) is an
  optional second source when enrich.so finds nobody.

To add Prospeo or another key later, edit `.env`.

### Step 6: Gmail

It asks for the Gmail address to send from (`SENDER_EMAIL`), then checks
whether sending already works. If not, you pick one of two ways:

**[1] App password (recommended).** No Google Cloud project needed.

1. Setup opens
   [myaccount.google.com/signinoptions/twosv](https://myaccount.google.com/signinoptions/twosv).
   App passwords need 2-Step Verification, so turn it on if it's off.
2. It opens
   [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords).
   Create one (call it CareerCompanion) and copy the 16 letters.
3. Paste it when asked (it's hidden; the spaces Google shows don't matter).
   Setup logs in to Gmail once to prove it works, without sending anything,
   and offers another try if it doesn't.

Some work or school (Google Workspace) accounts have app passwords turned off
by their admin. Use option 2 then.

**[2] Google Cloud (advanced).** Your own OAuth app, scope `gmail.send` only:
it can send as you and can't read your mail.

1. If the `gcloud` command is installed and logged in, setup creates a project
   and turns on the Gmail API for you. Otherwise it opens the console's
   new-project page and the Gmail API page: create a project, keep it
   selected, click **Enable**.
2. [Branding](https://console.cloud.google.com/auth/branding): **Get started**
   -> app name CareerCompanion, your email as support email -> Audience
   **External** -> your email as contact -> agree -> **Create**.
3. [Audience](https://console.cloud.google.com/auth/audience): **Test users ->
   Add users** -> your Gmail -> Save. Then **Publish app -> Confirm**, or the
   sign-in expires after 7 days.
4. [Clients](https://console.cloud.google.com/auth/clients): **Create client**
   -> Application type **Desktop app** -> Create -> **Download JSON**.
5. Setup watches `~/Downloads` for the `client_secret*.json` file (up to 10
   minutes), moves it into this folder (it's gitignored), and opens Google's
   sign-in. "Google hasn't verified this app" is expected for your own app:
   **Advanced -> Go to CareerCompanion -> Continue**. The three `GOOGLE_*`
   values are saved into `.env` for you.

When all three `GOOGLE_*` values are set they're used instead of an app
password.

---

## First run

```bash
./start.sh
```

It opens <http://127.0.0.1:8000> (`PORT=8001 ./start.sh` for another port).
Running it again while the app is up just opens the browser.

1. **Settings.** The dashboard says *"Start here: upload your CV in
   Settings"*. Upload your CV (PDF, DOCX or TXT); the AI fills in the form from
   it. Check what it extracted, then click **Save profile**. Drafts use the saved profile and résumé, so add anything the CV leaves out. The daily send cap is
   set here too. A value of 0 pauses new sends. Settings must be saved
   within 24 hours of extraction. A saved or seeded Resume PDF takes priority
   over an uploaded CV. Use **Download for review** to check the attachment.
2. **Dashboard.** Set "New companies to enrich" to `5` for a first test, then
   **Run now** and watch the live log.
3. **Review queue.** Read every draft, edit anything that's off, **Approve**
   the good ones and **Reject** the rest.
4. **Send.** Check **Settings → Limits** for daily and batch caps and the
   delay between attempts. The queue previews the count you can confirm.
   Each batch ends after at most that many attempts. The daily cap covers
   both single and batch sends and resets at midnight UTC. Set both delays
   to zero for no added wait. A zero batch size pauses batch sending only.

If a send was interrupted, inspect **sending** and **uncertain** in the
review queue. Check the address and subject in Gmail Sent. Confirming a sent
message records it locally. Confirming absence requires a fresh review before
another attempt. Resolve only after the original send has stopped.

Start small: send two or three approved drafts one at a time, and check them
in your Gmail **Sent** folder, before you start a batch.

Job boards: out of the box the app polls public job feeds (RemoteOK, Hacker
News "Who is hiring", The Muse, Remotive and more). The starter list of company job boards (Greenhouse, Lever, Ashby, ...) in
`starter/ats_companies.csv` is currently empty, so add the companies you care
about:

```bash
.venv/bin/python scripts/add_ats_companies.py greenhouse:stripe lever:ramp ashby:openai
.venv/bin/python scripts/add_ats_companies.py boards.txt   # one "platform,slug" per line
```

The slug is the company's id in a board URL (`boards.greenhouse.io/SLUG`,
`jobs.lever.co/SLUG`, `jobs.ashbyhq.com/SLUG`). Each board is checked before
it's saved.

---

## Setting up by hand (if setup.sh can't)

```bash
python3.12 -m venv .venv                 # or python3.11
.venv/bin/pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
```

Fill in `.env` (every secret starts empty; the comments show the format):

| Variable | Needed? | See |
|---|---|---|
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `DEEPSEEK_API_KEY` | at least one | step 3 |
| `ENRICH_API_KEY` | to send anything | step 5 |
| `PROSPEO_API_KEY` | optional | step 5 |
| `SENDER_EMAIL` + `GMAIL_APP_PASSWORD` | to send (app password route) | step 6 |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` | instead of the app password | step 6 |

For the Google Cloud route, after downloading the client JSON:

```bash
.venv/bin/python scripts/gmail_auth.py client_secret.json --write-env
```

`scripts/gcp_setup.sh` does the same from Google Cloud Shell, if you'd rather
not install anything locally; it prints the three values for you to paste.

Then run `./start.sh`. Keep the dashboard bound to the loopback interface.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `./setup.sh: Permission denied` | Run `bash setup.sh`, or `chmod +x setup.sh start.sh` once. |
| "No Python 3.11 or 3.12 found" | Install one (step 1), then run `./setup.sh` again. |
| "Gmail rejected the App Password" | Check 2-Step Verification is on, create a new app password at [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords), and run `./setup.sh` again. If Google won't let you create one, your Workspace admin has turned them off: use option 2 (Google Cloud) in step 6. |
| "Gmail's daily sending limit reached" | Gmail caps how much one account sends per day. The batch stops and the rest stay approved; send them tomorrow. Lower the daily send cap in Settings so you stay under it. |
| Dashboard says "Start here: upload your CV in Settings" | No profile yet. Settings -> upload your CV -> check the fields -> **Save**. Nothing is drafted until then. |
| "Configuration missing" page | It names what's missing. Run `./setup.sh`, or set it in `.env`, then restart `./start.sh`. |
| A key in `.env` seems to be ignored | The same variable is exported in your shell, and that wins. Setup points this out; remove it from your shell profile or make them match. |
| Dashboard says Gmail not connected | Normal until step 6 is done. Fetching, finding contacts and drafting still work. |
| `access_denied` during Google sign-in | Your address isn't a test user and the app isn't published (step 6, option 2, Audience). |
| Google sending worked, now `invalid_grant` | The app was left in Testing, where sign-ins expire after 7 days. **Publish app** on the Audience page, then run `./setup.sh` again. |
| No refresh token returned | Google issues one only on first consent. Remove the app at [myaccount.google.com/permissions](https://myaccount.google.com/permissions) and try again. |
| 0 jobs fetched, or very few | Add company boards with `scripts/add_ats_companies.py` (see First run). |
| Jobs fetched but 0 matched | The filter is deliberately strict (early-career engineering). Tune `scraper/keywords.py`, then run `.venv/bin/python -m pytest -q`. |
| Contacts are all `careers@` | Normal for small companies with no named person found. Still worth sending, lower priority. |

---

## Security notes

- `.env`, `client_secret*.json` and `data/` are gitignored and never go into a
  code-only zip. `setup.sh` creates `.env` readable only by you.
- An app password or Google refresh token can send mail as you until you
  revoke it at [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)
  or [myaccount.google.com/permissions](https://myaccount.google.com/permissions).
- Nothing is sent without you clicking Approve, and two caps limit volume:
  the daily send cap and emails per batch, both in **Settings → Limits**.
- Scraped job text reaches the AI as untrusted data inside explicit
  delimiters, and the prompt tells it never to follow instructions found
  there. Keep that guard if you edit `app/drafter.py`.
