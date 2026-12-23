# Job Outreach Pipeline

Automated job-search outreach for early-career engineering roles. Fetches
internship / new-grad / entry-level postings across five tracks — software,
AI/ML, data, robotics, and startup — finds the CEO / CTO / HR contact at each
hiring company, tags every job with the **resume track that fits it** and has
an AI (Claude, OpenAI or DeepSeek, whichever keys you have) draft a
personalized application email from your CV, then sends from your Gmail
**after you approve each one** in a dashboard. Everything runs on your own
machine. The local database is the only source of send history. If you used
a different database before, check Gmail Sent for previous outreach.

```
fetch jobs → tag role track → find contacts → AI drafts from your CV → YOU APPROVE → Gmail sends
```

**Targeting** is tuned in [`scraper/keywords.py`](scraper/keywords.py); your
profile comes from the CV you upload in Settings. Location scope is controlled
by the `LOCATION_MODE` env var (`all` by default — tag but never drop).

**Full setup guide: [SETUP.md](SETUP.md)** — what each setup step asks for
and where to get it, manual setup, and troubleshooting.

This is a single-user localhost app. There are no hosted accounts, invites,
remote database connections or automatic imports. Keep the dashboard on
127.0.0.1. Opening the dashboard uses local files. **Check Gmail connection**
tests your credentials without sending a message. Job boards, configured AI
models, contact providers and Gmail use the network when you run those
features. CV extraction sends extracted text to the selected AI
provider. Drafting sends profile material and job details.

## Quick start

macOS or Linux. From this folder:

```bash
./setup.sh     # once: Python, packages, AI keys, local storage, contacts, Gmail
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
left, and the real PDF, in a clean one-page resume template,
re-renders on the right as you type. One master list of experience, projects,
certifications and skills feeds all five track variants. Tick an item to put
it on a track, use the arrows to reorder, and write `**bold**` for bold text.
The editor saves locally in `profile/resume_saved.json`.
**Undo last save** restores the previous saved version. A saved or seed
résumé takes priority over the uploaded CV. Generated email PDFs omit the
phone field. Uploaded documents are attached unchanged, so check the exact
file using **Download for review** on a draft.

## Stack

FastAPI, Jinja templates, local JSON/JSONL under `data/db/`, and ReportLab.
Claude, OpenAI and DeepSeek are tried according to `LLM_ORDER`. Candidate
memory in `profile/candidate_memory.md` is optional. Contact discovery uses
enrich.so and optionally Prospeo. Gmail uses an app password via SMTP or
the Gmail API via OAuth.

## Sources

15 total: per-company ATS boards (Greenhouse, Lever, Ashby, Workable,
SmartRecruiters, Breezy — add yours with `scripts/add_ats_companies.py`) plus
RemoteOK, WeWorkRemotely, HN "who is hiring", Remotive, Jobicy, **The Muse**
(pre-filtered Entry Level / Internship), **Arbeitnow**, **Himalayas**, and
optional newsletter RSS feeds.

## Reviewing and sending

- New listings are stored in batches. Drafts use the newest dated posting
  for the company. Ties and undated postings use discovery time. Newsletter
  announcements without a company go to the dashboard for manual review.
- The model drafts a message and the guard checks numbers, names, links,
  formatting and relevance. Flagged drafts get the configured number of
  rewrites (one by default). Remaining issues are shown to the reviewer. Check all facts yourself.
- Approve edited or flagged drafts individually. Bulk approval checks for
  changes to the stored draft and recipient. Approval and sending are separate.
- **Settings → Limits** controls daily volume, emails per batch, and the
  minimum and maximum delay between attempts. Zero daily sends pauses all
  delivery. A batch size of zero pauses only batches. Two zero delays remove
  the extra wait. Daily capacity resets at midnight UTC.
- The queue shows how many attempts fit into your remaining allowance.
  Lowering a cap can stop a running batch. A larger cap never expands a
  confirmed batch. Start each new batch explicitly. Provider limits still apply.
- Settings also controls company and contact lookups, drafts, retries, job
  sources, writing checks, uploads and list sizes. A zero work budget skips
  that step. Zero retries keeps the first attempt. Zero list or CSV limits
  show all results. High volumes may cost more in provider credits.
- Existing MAX_SENDS_PER_RUN and MAX_CONTACTS_PER_COMPANY values in .env
  supply initial defaults. Saved limits take precedence without a restart.
- Each address is checked again before sending. An unavailable check leaves
  the draft approved. If a send is interrupted, check Gmail Sent and resolve
  it in the **sending** or **uncertain** tab before considering a retry.

## Local data and packaging

Back up `data/` and `profile/` together. Legacy database settings are ignored.
Your local send history cannot detect outreach sent from other copies.

From a Git checkout, create a code-only ZIP with the working versions of
tracked source files. Check the archive before sharing it.

```bash
.venv/bin/python scripts/build_share_zip.py
```

The default ZIP excludes credentials, personal profiles, outreach data and
freelance leads. The recipient runs `./setup.sh` with their own credentials.
The optional `--include-shared-keys` flag deliberately includes readable AI
and contact-provider keys. Their use is billed to you. Keep that ZIP private.

## Tests

Run `.venv/bin/python -m pytest -q`. Tests use temporary storage, synthetic
profiles and simulated service calls. ShellCheck runs when installed.
