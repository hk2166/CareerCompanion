# Shareable local build: design

Date: 2026-12-04. Status: approved by Hemant (Gmail App Password added the
same day).

## Intent

Hemant wants to hand CareerCompanion to other people as a zip. The person who
receives it unzips it, runs one `setup.sh`, and ends up with their own copy
running on their own Mac or Linux machine. It sends from their Gmail, using
their AI keys and their CV. Each copy belongs to one person. There is no
shared server and no hosting.

Today the app can't be shared this way. It needs a Supabase account. It is
also wired to Hemant personally: his name, employers, projects and resumes are
in the code. Anyone else who ran it would send emails written as Hemant.

## Goals

1. **Supabase becomes optional.** If both `SUPABASE_URL` and
   `SUPABASE_SERVICE_KEY` are set, the app uses Supabase exactly as it does
   today. If neither is set, it stores everything in plain-text JSON files on
   disk. Both paths must work, and Hemant's current Supabase setup must keep
   working unchanged.
2. **Hemant's personal data leaves the code.** A fresh copy knows nothing
   about Hemant. The recipient sets up their own profile by uploading a CV.
   Hemant's own copy behaves exactly as it does now.
3. **The AI falls back across providers.** Claude, OpenAI and DeepSeek are
   all supported. Whichever keys are set are tried in order, and if one fails
   the next one takes the call.
4. **Sending needs no Google Cloud project.** By default mail goes out
   through Gmail with an App Password. The Google Cloud OAuth route stays as
   an alternative, and Hemant's copy keeps using it.
5. **One `setup.sh`** walks a new person from an unzipped folder to a running
   app, and can be re-run safely.
6. **One command builds the zip**, and the zip can't contain secrets or
   Hemant's personal files.

## Non-goals

- Hosting, Vercel, or several people sharing one copy (raised and dropped
  this session).
- Windows support. The script targets macOS and Linux.
- Moving data between the local files and Supabase when someone switches.
  Each backend starts empty, apart from the starter job-board list.
- Google app verification, the consent-screen "Internal" audience, or any
  Google Cloud branding work. The default sending path doesn't use Google
  Cloud at all.
- Changing who the tool targets (early-career engineering roles) or the
  email prompts' assumption that the candidate is a student.

## Anti-goals (failures even if everything "works")

- The zip contains `.env`, `client_secret*.json`, `data/`, Hemant's resumes,
  his profile, `candidate_memory.md`, or the `clientscout/leads/` lead lists.
- A recipient's draft mentions any fact about Hemant.
- Hemant's own copy changes behaviour: different profiles, a lost saved
  resume, or Supabase no longer being used.
- Any weakening of the approve-before-send gate, the send caps, or the
  address check before sending.

## Constraints

- Python 3.11 or 3.12. On this Mac the default `python3` is 3.15, which is
  not tested, so the script must look for a supported version itself.
- `setup.sh` must run on macOS's built-in **bash 3.2**: no associative
  arrays and no `${var,,}`. It must also run on Linux bash, using
  `xdg-open` where macOS uses `open`.
- Several writers can touch the data at the same time. The FastAPI process
  writes from several threads (the pipeline uses 8 workers, plus the batch
  sender and LinkedIn threads). Separate processes write the same tables
  too: `scripts/run_pipeline.py`, `check_emails.py` and
  `add_ats_companies.py`, possibly while the dashboard is sending. Local
  storage has to be safe across processes, not just across threads.
- Tests patch `app.store` functions by name, so the public function names in
  `app/store.py` must not change.
- Almost every Supabase call is in `app/store.py`, about 40 functions. The
  one exception is `app/sender.py:108`, which calls `store.db()` directly
  and must move into a store function.
- **Tests ship in the zip and must pass on a fresh copy and on Hemant's
  copy.** Existing tests can be edited for this (Claude's call):
  - Tests that read Hemant's real files (`test_resume.py`,
    `test_profiles.py`, `test_memory.py`, `test_drafter_grounding.py`)
    switch to a fictional fixture profile under `tests/fixtures/`.
  - Checks that only make sense against his real files move to tests that
    skip when `profile/` is absent.
  - A conftest forces the local backend unless a test opts into the
    Supabase fakes. Tests that fake `store.db` (`test_mailcheck.py`,
    `test_bulk_approve.py`) patch the backend instead.

## Approaches considered

Hemant chose the overall direction in conversation: a local zip for one person
per copy rather than a hosted multi-user app, plain-text storage, Supabase
optional, and a single setup script.

- **Hosted multi-user on Vercel:** dropped. Vercel can't run the long
  background runs or the LinkedIn browser. Many users means Google app
  verification for `gmail.send`, and every table would need per-user
  ownership.
- **A setup script for today's code:** rejected. Recipients would need
  Supabase, and their emails would be drafted from Hemant's profile.
- **SQLite for local storage:** considered. It is sturdier under concurrent
  writes, but it isn't a text file, and Hemant asked for text. JSON with a
  lock is enough at this scale.
- **Making the Google app "Internal":** rejected. That audience only exists
  for Google Workspace organizations, so personal @gmail.com accounts can't
  use it. Workspace admins can also block it.
- **Google Cloud OAuth for every recipient:** rejected as the default.
  Someone has to set up a consent screen, branding and an OAuth client, and
  the token expires in 7 days unless the app is published. It stays as an
  optional advanced path.
- **Chosen:** an optional storage backend (Supabase or JSON files), personal
  data moved out of the code, a provider fallback chain, Gmail sending with
  an App Password by default (Hemant's choice), and `setup.sh` plus a
  `git archive` zip.

## Design

### 1. Storage: Supabase or local JSON

- **Choosing the backend at startup:** both Supabase variables set means
  Supabase. Neither set means local files. Exactly one set is a
  configuration error that names the missing variable, since it is almost
  certainly a typo. The dashboard shows which backend is in use somewhere
  small, such as the footer.
- `app/store.py` keeps every public function name and signature. The current
  Supabase code moves behind it unchanged, and a new local backend implements
  the same functions.
- **Local backend:** JSON files under `data/db/`, one per table (`companies`,
  `jobs`, `contacts`, `drafts`, `runs`, `ats_companies`, `settings`).
  - Every operation holds an OS file lock (`fcntl.flock` on
    `data/db/.lock`) and reads from disk each time, with no in-memory cache.
    That way a script and the dashboard can't overwrite each other's
    changes, and a draft just marked "sent" can't be reopened by a stale
    copy. (Claude's call.) Files are written atomically: write a temp file,
    then rename it.
  - IDs auto-increment per table. The unique keys from
    `supabase_schema.sql` hold here too: `companies.name`, `jobs.uid`,
    `contacts (company_id, email)`, `ats_companies (platform, slug)`.
  - Conditional updates (`claim_draft_for_send`, `update_draft_if_status`,
    `approve_drafts`) are atomic under the lock, so a draft can't be sent
    twice.
  - The `draft_queue` view is built in Python with the same columns.
  - Settings are a single object with the same defaults as `app_settings`.
  - The jobs table holds full job descriptions and grows every run, so it
    must not be rewritten in full on every insert. An append-only log, or
    something like it, is the builder's call.
- A shared set of behaviour tests runs against the local backend: uniqueness,
  upserts, conditional updates, the queue view, counts and "sent today". The
  existing Supabase tests stay as they are.

### 2. Personal data out of the code

- Everything about Hemant moves into a `profile/` folder: the facts now in
  `app/profiles.py` (name, education, experience, employers, the five track
  headlines and summaries, resume file paths), `candidate_memory.md`, the
  resume seed and saved files, the resume PDFs and `logos.png`.
  `app/profiles.py`, `app/memory.py` and `app/resume.py` read from there.
- `profile/` stays in Hemant's private git repo, so his backup and history
  are kept, but `.gitattributes` marks it `export-ignore` so it never
  reaches the zip. (This is Claude's call. The alternative is to gitignore
  it, which would drop it from git entirely.)
- **When `profile/` has no profile (a recipient's first run):**
  - The dashboard's first screen asks for a CV upload. The existing
    `cv_parser` fills name, headline and summary in Settings, and the
    uploaded file is kept under `data/` as the resume to attach.
  - That single profile is used for all five tracks. Jobs are still tagged
    by track. If the recipient builds a resume in the Resume editor, its
    per-track PDFs replace the uploaded file, as they do for Hemant today.
  - Drafting is blocked, with a clear message, until a profile exists.
    Sending is blocked until there is a resume to attach, because the prompt
    tells the AI that a resume is attached.
  - The employer list the guard checks is empty, so that one check doesn't
    apply. Having the CV parser also extract employers is left to the
    builder.
  - The resume editor starts from an empty template, not Hemant's seed.

### 3. AI provider fallback

- Providers are Anthropic (Claude), OpenAI and DeepSeek, each with a key and
  a model setting in `.env`. `LLM_ORDER` (default
  `anthropic,openai,deepseek`) sets the order, and providers with no key are
  skipped.
- The existing multi-key handling for Anthropic stays. When a provider fails
  in a way another provider could fix (bad key, billing, rate limit,
  overload, 5xx, network, or malformed output), the call moves to the next
  provider. If every provider fails, the error lists what each one returned.
- **A refusal does not fall through to another provider.** It is recorded
  against the draft, as it is today. (Claude's call: routing around a
  refusal is the wrong behaviour.)
- Drafts already store `model`, and that keeps showing which provider and
  model actually wrote each one.
- OpenAI and DeepSeek both use the `openai` SDK that is already installed.
  Current model IDs must be checked at build time, including whether
  `claude-opus-5` is still the right Claude default.

### 4. Sending: Gmail App Password by default

- **New `.env` setting:** `GMAIL_APP_PASSWORD`, together with the existing
  `SENDER_EMAIL`. This is the 16-character password from
  myaccount.google.com/apppasswords, which needs 2-Step Verification turned
  on. Google shows it as four groups separated by spaces, so strip the
  spaces before using it.
- **Which path `app/gmail_client.py` uses:**
  - all three `GOOGLE_*` OAuth values set → Gmail API, exactly as today
    (Hemant's copy);
  - otherwise `GMAIL_APP_PASSWORD` + `SENDER_EMAIL` set → SMTP to
    `smtp.gmail.com:587` with STARTTLS;
  - neither → "not connected". Fetching, finding contacts and drafting still
    work.
- `send_email` and `check_connection` keep their signatures, so the sender,
  the dashboard and the tests don't change.
  - Over SMTP, `send_email` returns the message's `Message-ID` header, which
    is stored where the Gmail message id goes today (`gmail_message_id`).
  - `check_connection` logs in to SMTP and disconnects without sending
    anything.
- **Readable errors:**
  - A rejected login (535) explains: 2-Step Verification must be on, and the
    app password has to be created again at that page.
  - Gmail's daily-limit error stops the batch instead of failing every
    remaining draft.
  - Workspace accounts whose admin has disabled app passwords are pointed to
    the advanced OAuth path.
- Gmail saves SMTP-sent mail to the Sent folder by itself.
- The dashboard banner says which method is connected.
- The approve-before-send gate, the caps, the 20–45 s pacing and the address
  check before each send all stay in front of both paths.

### 5. `setup.sh`

Re-runnable. Each step checks whether it is already done and skips if so.
Secrets are read without being echoed.

```
[0/7] Older copy? ........ "Updating from an older copy? Drag its folder here,
                           or press Enter." Copies .env, data/, profile/
                           (their CV and saved resume), client_secret*.json
                           and .linkedin_profile/ from it,
                           so sent history and keys carry over (Hemant's choice)
[1/7] Python 3.11/3.12 ... finds one; if none, prints the install command
                           (offers to run `brew install python@3.12` on a Mac)
[2/7] Packages ........... .venv + requirements.txt
[3/7] AI keys ............ Claude / OpenAI / DeepSeek, Enter to skip each;
                           at least one required
[4/7] Storage ............ Supabase URL + service key, or Enter for local files.
                           If given: opens the SQL editor and says to run
                           supabase_schema.sql
[5/7] Contacts ........... enrich.so key (warns that without it, nothing can be
                           sent: finding contacts and checking addresses need it);
                           Prospeo optional
[6/7] Gmail .............. asks for the Gmail address, then:
                           opens the 2-Step Verification page and the App
                           Passwords page, reads the password hidden, and logs
                           in once to prove it works.
                           "Advanced: use a Google Cloud OAuth app instead"
                           runs the OAuth steps below
[7/7] LinkedIn (optional)  installs Playwright + Chromium
Done → ./start.sh, then upload your CV on the first screen
```

**Advanced Gmail path (optional, the OAuth route):**
1. If `gcloud` is installed and logged in, create a project and enable the
   Gmail API automatically. Otherwise, open the console's new-project page
   and the Gmail API page.
2. Open the OAuth consent screen and print exact clicks: External, app name,
   `gmail.send` scope, their own address as a test user, then **Publish** so
   the token doesn't expire after 7 days.
3. Open Credentials and print exact clicks: Desktop app, Download JSON.
4. Wait for `client_secret*.json` to appear in `~/Downloads`, then move it
   into the project.
5. Run `scripts/gmail_auth.py`, extended so it writes `GOOGLE_CLIENT_ID`,
   `GOOGLE_CLIENT_SECRET` and `GOOGLE_REFRESH_TOKEN` into `.env` itself.
6. Ask for `SENDER_EMAIL`.

The script writes `.env` in place, keeps any values already set, and never
prints a secret back. `start.sh` drops its hardcoded
`/opt/homebrew/bin/python3.12` in favour of the same Python lookup, and uses
`xdg-open` on Linux.

### 6. Building the zip

- `.gitattributes` marks these `export-ignore`: `profile/`, `clientscout/`
  (an unrelated freelance-leads tool, including scraped lead lists),
  `docs/superpowers/`, `.vscode/`, `render.yaml`.
- The zip is built with
  `git archive --format=zip --prefix=CareerCompanion/ -o CareerCompanion.zip HEAD`,
  documented in the README. Since `.env`, `data/` and `client_secret*.json`
  are untracked, git can't include them.
- **"Knows nothing about Hemant" covers file contents, not just paths**
  (Claude's call). These shipped files need scrubbing:
  - his phone number in `tests/test_sender_guard.py`
  - his LinkedIn and personal-site URLs in `tests/test_guard.py`
  - "Hemant Yadav" placeholders in `settings.html` and `drafts.html`
  - comments naming him or his employers in `guard.py` and `keywords.py`
  - `memory.GITHUB_USERNAME = "hk2166"`. This becomes a profile field, so
    `scripts/refresh_memory.py` uses the owner's own GitHub, or none.
- **Zip test:** it builds the archive and checks both the file paths and the
  file contents.
  - It reads its list of banned strings at test time from `profile/` (name,
    phone, email, employers, URLs), so the list itself never ships.
  - It skips when `profile/` is absent, which is the case on a recipient's
    copy.

### 7. Starter list of job boards (Hemant's choice: ship it)

- Most jobs come from the `ats_companies` table: about 7.7k public company
  boards (Greenhouse, Lever, Ashby and others) that live in Hemant's
  Supabase. They were migrated there from an old scraper cache by
  `scripts/migrate_ats_companies.py`. Nothing in the code discovers new
  boards, so a fresh copy would otherwise poll only the ~10 public feeds.
- A one-off export script writes the boards into a tracked starter file,
  `starter/ats_companies.csv` with columns `company_name,platform,slug`.
  Hemant runs it once, with his Supabase keys in `.env`.
- On startup, if the `ats_companies` table is empty, the app loads the
  starter file into whichever backend is in use. That way neither a fresh
  copy nor an empty new Supabase project starts with nothing.
- This is public company board IDs, nothing personal, so it ships.
- If Hemant's Supabase project no longer exists, the list is lost. In that
  case the feature ships with an empty starter file and the README points to
  `scripts/add_ats_companies.py`.

### 8. Docs

`SETUP.md` is rewritten around `setup.sh`, with the manual steps kept as a
fallback. The README quick start becomes `./setup.sh` then `./start.sh`.
Render deployment moves to a short optional section or is dropped (builder's
call).

## Build order

1. Storage backend (tests green)
2. Personal data out of the code (Hemant's copy verified unchanged)
3. AI fallback
4. App Password sending
5. Starter job-board list (needs Hemant's Supabase keys once)
6. `setup.sh` (including importing from an older copy), `start.sh`, zip and docs

## Left to the builder

The JSON file layout details, the jobs log format, where the backend label
appears, whether the CV parser extracts employers, Render docs, and the
module structure inside `app/store.py`.
