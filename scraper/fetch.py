"""Pulls raw job postings from every source and applies the keyword filter.

Company boards come from the local store.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import partial

from scraper.filter import matches, seniority_signal, role_category, location_signal
from scraper.contact import extract_contact_email
from scraper.keywords import MAX_YEARS_EXPERIENCE
from scraper.sources.util import normalize_date, request_stats, valid_uid
from scraper.sources import (
    greenhouse, lever, ashby, workable, smartrecruiters, breezy,
    remoteok, weworkremotely, hackernews, remotive, jobicy, newsletters,
    themuse, arbeitnow, himalayas, career_feeds,
)

BOARD_VERIFIERS = {m.SOURCE_NAME: m.verify_slug for m in
                   (greenhouse, lever, ashby, workable, smartrecruiters, breezy)}

SLUG_FETCHERS = {
    "greenhouse": greenhouse.fetch_jobs,
    "lever": lever.fetch_jobs,
    "ashby": ashby.fetch_jobs,
    "workable": workable.fetch_jobs,
    "smartrecruiters": smartrecruiters.fetch_jobs,
    "breezy": breezy.fetch_jobs,
}

NO_SLUG_SOURCES = [
    ("simplify_internships", career_feeds.internships),
    ("simplify_grads", career_feeds.new_grads),
    ("remotefirst", career_feeds.remote_first),
    ("remotejobs", career_feeds.remote_jobs),
    *((name, partial(career_feeds.developer_jobs, name)) for name in career_feeds.DEVELOPER_FEEDS),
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


def _read_source(task):
    label, fn, limit = task
    with request_stats() as stats:
        got = []
        if limit == 0:
            stats["paused"] = True
        elif label == "newsletters" and not newsletters.NEWSLETTER_FEEDS:
            stats["unconfigured"] = True
        else:
            try:
                got = fn() if limit is None else fn(limit=limit)
            except Exception as exc:
                # Never persist URLs, credentials or third-party response bodies.
                stats["error"] = stats["error"] or type(exc).__name__
        stats["postings"] = len(got)
        return label, got, stats


def fetch_all(ats_companies, log=print, max_workers=8, *, source_limits=None, source_stats=None, board_names=None):
    """Independent reads run concurrently. Preserve source priority on merge."""
    limits = source_limits or {}
    tasks = [(name, fn, limits.get(name)) for name, fn in NO_SLUG_SOURCES]
    boards = [(p, s) for p, s in ats_companies if p in SLUG_FETCHERS]
    tasks.extend((f"{platform}/{slug}", partial(SLUG_FETCHERS[platform], slug), None)
                 for platform, slug in boards)
    results = [[] for _ in tasks]
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_read_source, task): i for i, task in enumerate(tasks)}
        for future in as_completed(futures):
            label, got, stats = future.result()
            if board_names and label in board_names:
                for job in got:
                    if not job.get("company") or job["company"] == label.split("/", 1)[1]:
                        job["company"] = board_names[label]
            results[futures[future]] = got
            if source_stats is not None:
                source_stats[label] = stats
            if stats.get("paused"):
                log(f"  {label}: paused in Settings")
                continue
            if stats.get("unconfigured"):
                log(f"  {label}: no feeds configured")
                continue
            detail = f"{len(got)} postings"
            if stats["retries"]:
                detail += f" · {stats['retries']} retry attempts"
            if stats["error"]:
                detail += f" · {stats['error']}"
            prefix = "! " if stats["error"] else ""
            log(f"  {prefix}{label}: {detail}")
    if not boards:
        log("  No active company boards. See Settings → Job sources.")
    return [job for group in results for job in group]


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
