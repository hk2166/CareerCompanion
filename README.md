# Job Outreach Pipeline

Automated job-search outreach for early-career engineering roles. Fetches
internship / new-grad / entry-level postings across five tracks — software,
AI/ML, data, robotics, and startup — finds the CEO / CTO / HR contact at each
hiring company, tags every job with the **resume track that fits it** and has
DeepSeek draft a personalized application email from that resume, then sends via
Gmail **after you approve each one** in a dashboard. State lives in Supabase so
nobody gets contacted twice.

```
fetch jobs → tag role track → find contacts → DeepSeek drafts (right resume) → YOU APPROVE → Gmail sends
```

**Targeting** is tuned in [`scraper/keywords.py`](scraper/keywords.py) and the
five candidate profiles live in [`app/profiles.py`](app/profiles.py), generated
from the resumes in `resume_assets/`. Location scope is controlled by the
`LOCATION_MODE` env var (`all` by default — tag but never drop).

**Full setup instructions: [SETUP.md](SETUP.md)** — credentials, running on a
Mac, and deploying to Render.

## Quick start

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # then fill it in — see SETUP.md
.venv/bin/uvicorn app.main:app --reload --port 8000
```

**After the first setup**, launch it anytime with:

```bash
./start.sh
```

Creates the venv if it's missing, checks `.env` exists, starts the server,
and opens your browser to it. If it's already running, running it again just
opens the existing tab instead of starting a second copy.

## Resume editor

The **Resume** page in the dashboard edits your resume live: the form is on the
left, and the real PDF, in the same LaTeX-style template as `resume_assets/`,
re-renders on the right as you type. One master list of experience, projects,
certifications and skills feeds all five track variants. Tick an item to put
it on a track, use the arrows to reorder, and write `**bold**` for bold text.
Once saved (locally, to `resume_assets/resume_saved.json` -- the resume never
touches Supabase), the edited resume is what gets attached
to outreach emails, and it's also ground truth for the drafter. Until the first
save, the original PDFs in `resume_assets/` are used. **Undo last save** restores
the previous version.

## Stack

FastAPI (API + server-rendered dashboard, one service) · Supabase (Postgres) ·
**Claude (`claude-opus-5`) for drafting and CV parsing** via the Anthropic SDK,
with DeepSeek as fallback when no Anthropic key is set (`app/llm.py`) ·
`candidate_memory.md` as extra drafting ground truth, with a GitHub-synced
projects block (`scripts/refresh_memory.py`) · enrich.so + Prospeo for contact
discovery · Gmail API for sending · deploys to Render.

## Sources

15 total: per-company ATS boards (Greenhouse, Lever, Ashby, Workable,
SmartRecruiters, Breezy — add yours with `scripts/add_ats_companies.py`) plus
RemoteOK, WeWorkRemotely, HN "who is hiring", Remotive, Jobicy, **The Muse**
(pre-filtered Entry Level / Internship), **Arbeitnow**, **Himalayas**, and
optional newsletter RSS feeds.

## Safety

Nothing sends without a human clicking Approve. Every DeepSeek draft passes a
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
reputation. Scraped job text is passed to DeepSeek as untrusted data.
