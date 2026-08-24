"""Pulls raw job postings from every source and applies the keyword filter.

Differs from `personal-use/run.py` in one important way: the list of tracked
ATS companies comes from Supabase, not a local SQLite file. Render's disk is
ephemeral, so anything that must survive a restart lives in Postgres.
"""

import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from scraper.filter import matches, seniority_signal
from scraper.contact import extract_contact_email
from scraper.sources import (
    greenhouse, lever, ashby, workable, smartrecruiters, breezy,
    remoteok, weworkremotely, hackernews, remotive, jobicy, newsletters,
)

SLUG_FETCHERS = {
    "greenhouse": greenhouse.fetch_jobs,
    "lever": lever.fetch_jobs,
    "ashby": ashby.fetch_jobs,
    "workable": workable.fetch_jobs,
    "smartrecruiters": smartrecruiters.fetch_jobs,
    "breezy": breezy.fetch_jobs,
}

NO_SLUG_SOURCES = [
    ("remoteok", remoteok.fetch_jobs),
    ("weworkremotely", weworkremotely.fetch_jobs),
    ("hackernews", hackernews.fetch_jobs),
    ("remotive", remotive.fetch_jobs),
    ("jobicy", jobicy.fetch_jobs),
    ("newsletters", newsletters.fetch_jobs),
]


def fetch_all(ats_companies, log=print, max_workers=30):
    """ats_companies: iterable of (platform, slug) tuples from Supabase.
    Each source is isolated -- one failing source never stops the others."""
    postings = []

    for label, fn in NO_SLUG_SOURCES:
        try:
            got = fn()
            log(f"  {label}: {len(got)} postings")
            postings.extend(got)
        except Exception as e:
            log(f"  ! {label} failed: {e}")

    pairs = [(p, s) for p, s in ats_companies if p in SLUG_FETCHERS]
    if pairs:
        failures = 0
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {
                pool.submit(SLUG_FETCHERS[platform], slug): (platform, slug)
                for platform, slug in pairs
            }
            for fut in as_completed(futures):
                try:
                    postings.extend(fut.result())
                except Exception:
                    failures += 1
        log(f"  ATS boards: {len(pairs)} queried"
            f"{f' ({failures} failed)' if failures else ''}")
    else:
        log("  (no tracked ATS companies -- see scripts/migrate_ats_companies.py)")

    return postings


def filter_postings(postings):
    """Applies the same strict GTM-Engineer filter as the personal-use tool,
    and normalizes each match into the shape the pipeline stores."""
    out = []
    for p in postings:
        title = p.get("title", "")
        description = p.get("description", "")
        if not matches(title, description):
            continue
        out.append({
            "source": p.get("source", ""),
            "company_name": (p.get("company") or "").strip(),
            "title": title,
            "location": p.get("location", ""),
            "url": p.get("url", ""),
            "posted_at": str(p.get("posted_at") or ""),
            "uid": p.get("uid", ""),
            "seniority_signal": seniority_signal(title),
            "posting_email": extract_contact_email(description),
            "description": (description or "")[:4000],
        })
    return out
