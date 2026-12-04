"""Starter list of company job boards, loaded on a fresh copy's first run."""

import csv

from app import config, store

STARTER_FILE = config.ROOT / "starter" / "ats_companies.csv"


def load_starter_boards():
    """Rows from the starter CSV; [] when the file is missing."""
    if not STARTER_FILE.exists():
        return []
    rows = []
    with open(STARTER_FILE, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            platform = (r.get("platform") or "").strip()
            slug = (r.get("slug") or "").strip()
            if platform and slug:
                rows.append({"company_name": (r.get("company_name") or "").strip(),
                             "platform": platform, "slug": slug})
    return rows


def seed_ats_companies_if_empty(log=lambda m: None):
    """Load the starter boards when the table is empty. Returns how many."""
    if store.has_ats_companies():
        return 0
    rows = load_starter_boards()
    if not rows:
        return 0
    n = store.upsert_ats_companies(rows)
    if n:
        log(f"Loaded {n} starter job boards")
    return n
