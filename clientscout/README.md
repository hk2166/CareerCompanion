# clientscout — a lead-finding agent for freelance/retainer income

Standalone from the job-outreach app. It finds you two kinds of leads and
writes them to CSV/Markdown you act on by hand. It does **not** send anything.

Two tracks, because they need different outreach:

1. **Local businesses** (`scout_local.py`) — coaching centres, clinics, shops
   in Delhi NCR that have a phone number but **no website**. These are website
   / automation retainer prospects. Source: OpenStreetMap (Overpass API, free,
   legal). Output is a **call/WhatsApp list**, because in India these owners
   answer phones and walk-ins, not cold email. The agent (Claude) writes a
   one-line opener and a specific pitch angle per lead.

2. **Technical-writing programs** (`writing_targets.py`) — a curated, checked
   list of dev-content programs that pay for tutorials ($100–400), with the
   real "write for us" URL and an angle matched to your projects. This is a
   list to pitch, not scraped outreach — these programs invite pitches.

## What this is NOT

- No Upwork/Fiverr automation. Automated proposals violate their ToS and get
  you banned. Use `freelance_watch.py` only to *monitor* new listings; you
  write every proposal yourself.
- No auto-sending. Every lead is something you contact personally.

## Run

    cd /Users/hemant/Desktop/personal/scraper
    .venv/bin/python clientscout/scout_local.py --area delhi --category coaching
    .venv/bin/python clientscout/writing_targets.py
    .venv/bin/python clientscout/freelance_watch.py "python automation"

Leads land in `clientscout/leads/`. Uses the same ANTHROPIC_API_KEY from .env
for the per-lead pitch angle (skips the AI step if no key).
