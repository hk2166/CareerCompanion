# Job Outreach Pipeline

Automated job-search outreach for early-career engineering roles. Fetches
internship / new-grad / entry-level postings across five tracks — software,
AI/ML, data, robotics, and startup — finds the CEO / CTO / HR contact at each
hiring company, tags every job with the **resume track that fits it** and has
an AI (Claude, OpenAI or DeepSeek, whichever keys you have) draft a
personalized application email from your CV, then sends from your Gmail
**after you approve each one** in a dashboard. Everything runs on your own
machine; sent history is kept (in local files, or Supabase if you prefer) so
nobody gets contacted twice.

```
fetch jobs → tag role track → find contacts → AI drafts from your CV → YOU APPROVE → Gmail sends
```

**Targeting** is tuned in [`scraper/keywords.py`](scraper/keywords.py); your
profile comes from the CV you upload in Settings. Location scope is controlled
by the `LOCATION_MODE` env var (`all` by default — tag but never drop).

**Full setup guide: [SETUP.md](SETUP.md)** — what each setup step asks for
and where to get it, the manual fallback, and troubleshooting.

## Quick start

macOS or Linux. From this folder:

```bash
./setup.sh     # once: Python, packages, AI keys, storage, contacts, Gmail
./start.sh     # every time: starts the app and opens your browser
```

Then upload your CV in **Settings** (the dashboard links to it).

`setup.sh` is safe to re-run: finished steps are skipped and values already in
`.env` are kept. `start.sh` opens the existing tab instead of starting a second
copy if the app is already running.

**Job boards:** besides the public job feeds, the app polls company job boards
(Greenhouse, Lever, Ashby, ...) from the `ats_companies` list. The starter list
that seeds it, `starter/ats_companies.csv`, is **empty for now**, so add the
companies you want with
[`scripts/add_ats_companies.py`](scripts/add_ats_companies.py), e.g.
`.venv/bin/python scripts/add_ats_companies.py greenhouse:stripe lever:ramp`.

## Resume editor

The **Resume** page in the dashboard edits your resume live: the form is on the
left, and the real PDF, in the same LaTeX-style template as `profile/`,
re-renders on the right as you type. One master list of experience, projects,
certifications and skills feeds all five track variants. Tick an item to put
it on a track, use the arrows to reorder, and write `**bold**` for bold text.
Once saved (locally, to `profile/resume_saved.json` -- the resume never
touches Supabase), the edited resume is what gets attached
to outreach emails, and it's also ground truth for the drafter. Until the first
save, the CV you uploaded in Settings is attached. **Undo last save** restores
the previous version.

## LinkedIn outreach

The **LinkedIn** page reaches founders and CXOs among your own 1st-degree
connections, through a real Chromium window on your machine whose screen is
streamed live into the dashboard:

```
scrape connections → match founders/CXOs → check 1+ yr experience & finished degree
  → find emails (enrich.so) → draft short DMs → YOU APPROVE → sent as chat bubbles, slowly
```

- Matches by headline, one person per company, never your own employers; only
  people whose profile shows a finished degree and 12+ months of real work.
- DMs are about 40 words, sent as three bubbles (greeting, one line, one
  question), checked by the same guard as the emails, with per-part history.
- Human-paced input and hard limits: warm-up from 5/day, at most 15/day and
  50/week, Mon-Fri working hours, random gaps, and a full stop on any LinkedIn
  checkpoint or restriction page.
- Local only: `./setup.sh` installs it if you say yes at its LinkedIn step
  (Playwright 1.64.0 and Chromium). Scraped data (`data/`) and the logged-in
  browser profile (`.linkedin_profile/`) are gitignored.

Docs: **[docs/linkedin-outreach.md](docs/linkedin-outreach.md)** (how it works,
setup, files) and **[docs/linkedin-safety-rules.md](docs/linkedin-safety-rules.md)**
(the account-safety rules, written to share). Automating LinkedIn is against its
User Agreement; these rules lower the risk to your account, they don't remove it.

## Stack

FastAPI (API + server-rendered dashboard, one service) · local JSON files
under `data/db/`, or Supabase (Postgres) when both Supabase variables are set ·
**Claude, OpenAI and DeepSeek for drafting and CV parsing**, tried in
`LLM_ORDER` with failover (`app/llm.py`) ·
`profile/candidate_memory.md` as extra drafting ground truth, with a GitHub-synced
projects block (`scripts/refresh_memory.py`) · enrich.so + Prospeo for contact
discovery · Gmail (App Password over SMTP, or the Gmail API with Google Cloud
OAuth) for sending · Playwright (local only) for LinkedIn.

## Sources

15 total: per-company ATS boards (Greenhouse, Lever, Ashby, Workable,
SmartRecruiters, Breezy — add yours with `scripts/add_ats_companies.py`) plus
RemoteOK, WeWorkRemotely, HN "who is hiring", Remotive, Jobicy, **The Muse**
(pre-filtered Entry Level / Internship), **Arbeitnow**, **Himalayas**, and
optional newsletter RSS feeds.

## Safety

Nothing sends without a human clicking Approve. Every AI draft passes a
**guard layer** (`app/guard.py`): any number not present in the resume profile
or job posting, claimed years of experience, placeholder text, invented
recipient names, and AI-cliché phrasing are caught, retried once with
feedback, and flagged in red for the reviewer if they persist. A grounding
check also catches templated emails: a draft must pick up something specific
from *this* posting (a tool it names, what the team builds) that isn't
everyday English, job-ad boilerplate, or the candidate's own material. The
common-word list behind it is `app/common_words.txt`, regenerated from the
scraped postings by `scripts/build_common_words.py`. Every address is
checked with enrich.so's email validation (`app/mailcheck.py`) when a contact
is found and again right before Gmail, so mail to a mailbox that doesn't
exist is never sent: guessed `careers@` inboxes are swapped for one that
works (`jobs@`, `hiring@`, ...), and drafts with no working address land in
the **undeliverable** tab. `scripts/check_emails.py` sweeps contacts stored
before the check existed and marks past sends to dead mailboxes **bounced**.
Two independent
caps (`daily_send_cap` in the dashboard, `MAX_SENDS_PER_RUN` in env) limit
volume, and batch sends are paced 20–45s apart to protect your Gmail
reputation. Scraped job text is passed to the AI as untrusted data.

LinkedIn DMs follow the same rule (nothing sends without approval by default)
plus their own limits; see [docs/linkedin-safety-rules.md](docs/linkedin-safety-rules.md).

## Sharing a copy

Commit first: uncommitted changes aren't included in the zip. Then, from the
repo root:

```bash
git archive --format=zip --prefix=CareerCompanion/ -o ../CareerCompanion.zip HEAD
```

The zip carries the code only. `profile/` (your resumes, saved resume and
memory), `clientscout/`, `data/`, `.env` and any PDFs stay out; `.gitattributes`
marks what is export-ignored, and `tests/test_zip_contents.py` checks that no
personal detail of yours is left in a shipped file.
