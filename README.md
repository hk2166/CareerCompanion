# Outreach Pipeline

Automated job-outreach system. Fetches GTM-relevant job postings, finds
HR / founder+CEO / Growth / CTO contacts at each hiring company, has
DeepSeek draft a personalized email per contact, and sends via Gmail
**after you approve each one** in a dashboard. State lives in Supabase so
nobody gets contacted twice. Everything found is also exportable as one
CSV (companies + contacts) from the dashboard.

```
fetch jobs → find contacts → DeepSeek drafts → YOU APPROVE → Gmail sends
```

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

## Stack

FastAPI (API + server-rendered dashboard, one service) · Supabase (Postgres) ·
DeepSeek `deepseek-chat` for drafting (OpenAI-compatible API) · enrich.so for
contact discovery · Gmail API for sending · deploys to Render.

## Safety

Nothing sends without a human clicking Approve. Two independent caps
(`daily_send_cap` in the dashboard, `MAX_SENDS_PER_RUN` in env) limit volume.
DeepSeek is instructed never to invent experience, and scraped job text is
passed to it as untrusted data.
