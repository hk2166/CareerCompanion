# CareerCompanion: setup guide

CareerCompanion finds early-career engineering jobs, works out who to write to
at each company, drafts an email from your CV, and sends it from your Gmail
**after you approve it and confirm sending** in a dashboard on your own machine.

```
fetch jobs -> find CEO / CTO / HR -> AI drafts from your CV -> YOU APPROVE -> Gmail sends
```

Use Python 3.11 or 3.12. Extract the source into a writable private directory. Keep each operating system’s virtual environment separate.

## Windows

1. Install [Python for Windows](https://www.python.org/downloads/windows/) with the Python launcher or add Python to PATH. Open PowerShell in the extracted folder.
2. Run `.\setup.cmd`. This creates `.venv`, installs dependencies and offers an AI key and optional model name. Enter skips AI for search-only use. Existing keys are preserved. You can run setup again later.
3. Run `.\start.cmd` and leave its console open. Open [the dashboard](http://127.0.0.1:8000/) if it doesn’t open automatically. For a different port, run `$env:PORT = "8001"` first.
4. Open **Settings** for contacts, Gmail, limits and your CV. Windows Credential Manager stores dashboard credentials. The setup AI key goes into the private `.env` file. Use a personal Windows account and keep that folder out of shared drives.
5. Press Ctrl+C in the running console to stop. For commands below, substitute `.venv\Scripts\python.exe` for `.venv/bin/python`, and `.\start.cmd` for `./start.sh`. The Bash installer and its migration steps are optional on Windows.

For a manual Windows install, run these commands from the project root. No PowerShell execution-policy changes are needed.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start.cmd
```

## macOS and Linux

In Terminal, run these commands from the project folder.

```bash
bash setup.sh
bash start.sh
```

The guided Bash installer requires an AI key. For a search-only start use the manual installation below and leave the keys blank. Skip contact and Gmail prompts to configure them through Settings. Stop the server with Ctrl+C. Rerun setup after a dependency update.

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

Check your account for API access, model availability and billing before using it.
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

### Step 5 · Contacts

Choose **Settings → Contact providers**. Paste one API key at a time and click **Save key**. Saved means stored locally. API access and credits are checked when the service is used. The [provider matrix](README.md#contact-providers) lists each service and its equivalent environment key.

- **Hunter only** — add a [Hunter key](https://hunter.io/api-documentation/v2) and select Hunter as the verifier. Domain Search looks at up to ten personal work addresses per company, filters by domain and hiring role, then checks selected emails.
- **Apollo and Bouncer** — create an [Apollo key](https://developer.apollo.io/) with [People Search](https://docs.apollo.io/reference/people-api-search) and [Bulk People Enrichment](https://docs.apollo.io/reference/bulk-people-enrichment). Add a [Bouncer key](https://docs.usebouncer.com/quick-start) and select Bouncer. Apollo requests work emails only.
- **enrich.so** — add [enrich.so](https://enrich.so) for search and validation. Optionally add [Prospeo](https://prospeo.io) for missing work emails.

Click **Save verifier**. Automatic selects enrich.so, then Hunter, then Bouncer based on configured keys. Failed checks do not switch services. If your keyring is locked or you run out of credits, fix that before retrying. A verifier is required to send from any Gmail account.

After editing `.env`, stop the running app and start it again with `./start.sh`.
The dashboard shows **Apollo first** when configured and enabled.

Apollo enrichment can use credits. Under **Settings → Jobs, contacts and drafts**,
**People to enrich via Apollo per run** starts at 25. This limit applies across
companies and counts each person requested, including failed lookups. Set it
to 0 to skip Apollo. Company and contact limits still apply. The dashboard's
**Apollo lookups** column shows the number of people requested. If Apollo
returns an error, the run log reports it and the other providers continue.
The next run can use Apollo again.

### Step 6: Gmail

**Dashboard setup** works without editing `.env`. Skip the Gmail prompt
in the installer, start the app, and open **Settings → Gmail accounts**.
The original Gmail login, if present, appears automatically.

1. Enter a Google address and its [16-character app password](https://myaccount.google.com/apppasswords).
   [Google requires 2-Step Verification](https://support.google.com/accounts/answer/185833).
   Click **Test & add account** to check the login without sending a message.
   Repeat for each account. New passwords use [the system keyring](https://keyring.readthedocs.io/),
   such as macOS Keychain, Windows Credential Manager or Linux Secret Service. Unlock it before adding
   or using accounts. If you move to another computer, reconnect these accounts.
2. Set the rolling 24-hour limit and **Enabled** flag on each row, then
   **Save account**. The default is 500. Google can impose lower limits,
   and the app cannot count mail sent elsewhere. Review
   [Gmail limits](https://support.google.com/mail/answer/22839) and
   [Google account types](https://support.google.com/mail/answer/12921167)
   before choosing a higher Workspace limit.
3. Choose **Use combined limit** and **Save limits** to apply the current
   sum to both global caps, or set smaller limits. Each batch rotates among
   the listed senders with space left. Newly added accounts wait for the
   next confirmation. A quota error stops the batch. Check the recorded
   sender on interrupted deliveries before resolving them.

**Installer setup** remains available for the original account.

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

**Settings → Schedule** can search every 6, 12 or 24 hours while the server
is running. Search only stores matching postings. The other options use the
saved enrichment and drafting limits on every run and can spend credits.
No option approves or sends drafts. Turn the frequency off to stop future runs.

**Settings → Job sources** controls location scope and listing limits, including
SimplifyJobs internships and new grad roles, RemoteJobs.org and Remote First Jobs.
The app also polls public job feeds (RemoteOK, Hacker
News "Who is hiring", Remotive, Python.org, GolangProjects and FOSS Jobs). A zero limit pauses that feed. The Muse can return HTTP 403 or 404. The app records the error and continues with other feeds.

**Settings → Company boards** shows 25 Greenhouse and Ashby starter boards on an empty installation. Existing board lists are preserved. To add a company, choose its platform, enter the board slug and click **Verify and add**. Pause individual boards here or set **Company boards per search** to zero to skip all. For a bulk import from the terminal, use the following commands.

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
| `ENRICH_API_KEY`, `HUNTER_API_KEY`, `BOUNCER_API_KEY` | one verifier for sending, or set it in the dashboard | step 5 |
| `APOLLO_API_KEY` | optional, searches first | step 5 |
| `PROSPEO_API_KEY` | optional | step 5 |
| `SENDER_EMAIL` + `GMAIL_APP_PASSWORD` | optional original login, or add accounts in Settings | step 6 |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` | instead of the app password | step 6 |

For the Google Cloud route, after downloading the client JSON:

```bash
.venv/bin/python scripts/gmail_auth.py client_secret.json --write-env
```

`scripts/gcp_setup.sh` does the same from Google Cloud Shell, if you'd rather
not install anything locally; it prints the three values for you to paste.

Then run `./start.sh`. Keep the dashboard bound to the loopback interface.

---

## Reading a run

Open **Dashboard → Recent runs → Sources and providers** for searches made with this version. Posting counts are raw listings before filtering and deduplication. A feed can return partial results and a warning if a later page failed. Provider rates count successful requests divided by all requests for that service. Valid and invalid email verdicts both count as completed checks. Unknown verdicts appear as issues. Contact totals count newly stored addresses, including generic inboxes labelled as guesses.

For missed companies, use **Settings → Jobs, contacts and drafts**. The defaults allow five retries across companies per run, a 24-hour gap and two additional attempts per missed company. Retries only use company slots left after first attempts. Existing contacts and drafts prevent retries. Set either retry count to zero to stop. Review the provider costs before increasing these settings.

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
| Apollo reports exhausted credits | Wait for credits to renew or check the Apollo billing page. Other configured providers continue. Set the Apollo limit to 0 to pause future requests. Increasing the local limit does not add credits. |
| A job feed reports HTTP 403 or 404 | Check public access to that feed. Set its limit to 0 to pause it. Other sources still run. |
| Simplify download times out | The app allows a 45-second read timeout and retries once. Check the next run or pause the source in Settings. |
| No newsletter feeds configured | This is optional. The newsletter reader uses the NEWSLETTER_FEEDS list in scraper/keywords.py. |
| 0 jobs fetched, or very few | Check **Settings → Job sources** and verify company boards. |
| Jobs fetched but 0 matched | The filter is deliberately strict (early-career engineering). Tune `scraper/keywords.py`, then run `.venv/bin/python -m pytest -q`. |
| Contacts are all `careers@` | Normal for small companies with no named person found. Still worth sending, lower priority. |

---

## Security notes

- `.env`, `client_secret*.json` and `data/` are gitignored and never go into a
  code-only zip. `setup.sh` creates `.env` readable only by you.
- An app password or Google refresh token can send mail as you until you
  revoke it at [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)
  or [myaccount.google.com/permissions](https://myaccount.google.com/permissions).
- Approval and sending are separate. Overall daily and batch limits in
  **Settings → Limits** work alongside each account's rolling limit.
- Scraped job text reaches the AI as untrusted data inside explicit
  delimiters, and the prompt tells it never to follow instructions found
  there. Keep that guard if you edit `app/drafter.py`.
