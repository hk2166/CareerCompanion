"""Pulls raw job postings from every source and applies the keyword filter.

Company boards come from the local store.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed

from scraper.filter import matches, seniority_signal, role_category, location_signal
from scraper.contact import extract_contact_email
from scraper.keywords import MAX_YEARS_EXPERIENCE
from scraper.sources.util import normalize_date, valid_uid
from scraper.sources import (
    greenhouse, lever, ashby, workable, smartrecruiters, breezy,
    remoteok, weworkremotely, hackernews, remotive, jobicy, newsletters,
    themuse, arbeitnow, himalayas,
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
    ("themuse", themuse.fetch_jobs),
    ("arbeitnow", arbeitnow.fetch_jobs),
    ("himalayas", himalayas.fetch_jobs),
    ("newsletters", newsletters.fetch_jobs),
]


def fetch_all(ats_companies, log=print, max_workers=30, *, source_limits=None):
    """ats_companies: iterable of (platform, slug) tuples from local storage.
    Each source is isolated -- one failing source never stops the others."""
    postings = []

    for label, fn in NO_SLUG_SOURCES:
        try:
            limit = (source_limits or {}).get(label)
            if limit == 0:
                log(f"  {label}: paused in Settings")
                continue
            got = fn() if limit is None else fn(limit=limit)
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
        log("  (no tracked ATS companies -- see scripts/add_ats_companies.py)")

    return postings


# Location filter modes for filter_postings(location_mode=...). Default is
# "all" (tag but never drop) -- for a student, missing a good remote role is
# worse than seeing an extra onsite one. The tighter modes are opt-in via the
# LOCATION_MODE env var (wired through app/pipeline.py).
_LOCATION_KEEP = {
    "remote": {"remote", "remote (india)"},
    "india": {"india", "remote (india)"},
    "india_or_remote": {"india", "remote", "remote (india)"},
}


def filter_postings(postings, location_mode=None, *, max_years=MAX_YEARS_EXPERIENCE):
    """Keeps only postings that pass the early-career engineering filter and
    normalizes each into the shape the pipeline stores. Tags every match with
    its resume track (role_category) and a location signal. location_mode, when
    set to remote / india / india_or_remote, additionally drops postings whose
    detected location isn't in scope; the default keeps everything."""
    keep = _LOCATION_KEEP.get((location_mode or "all").lower())
    out = []
    for p in postings:
        title = p.get("title", "")
        description = p.get("description", "")
        location = p.get("location", "")
        if not matches(title, description, max_years=max_years):
            continue
        loc_sig = location_signal(location, title, description)
        if keep is not None and loc_sig not in keep:
            continue
        out.append({
            "source": p.get("source", ""),
            "company_name": (p.get("company") or "").strip(),
            "title": title,
            "location": location,
            "location_signal": loc_sig,
            "url": p.get("url", ""),
            "posted_at": normalize_date(p.get("posted_at")),
            "uid": p.get("uid", "") if valid_uid(p.get("uid")) else "",
            "role_category": role_category(title, description),
            "seniority_signal": seniority_signal(title, description),
            "posting_email": extract_contact_email(description),
            "description": (description or "")[:4000],
        })
    return out
