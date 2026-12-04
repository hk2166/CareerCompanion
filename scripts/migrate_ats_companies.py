#!/usr/bin/env python3
"""Pushes the local SQLite ATS company cache into Supabase.

The personal-use scraper has ~7.7k verified Greenhouse/Lever/Ashby boards in
data/jobs.db. Render's filesystem is ephemeral, so that cache has to live in
Postgres for the deployed service to poll those boards.

Run once, locally:

    python3 scripts/migrate_ats_companies.py \
        ../personal-use/data/jobs.db

Safe to re-run -- rows upsert on (platform, slug).
"""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import store_supabase as store  # noqa: E402


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    db_path = Path(sys.argv[1]).expanduser()
    if not db_path.exists():
        print(f"ERROR: {db_path} not found.")
        sys.exit(1)

    conn = sqlite3.connect(str(db_path))
    rows = conn.execute(
        "SELECT company_name, platform, slug FROM company_sources"
    ).fetchall()
    conn.close()

    payload = [
        {"company_name": name, "platform": platform, "slug": slug}
        for name, platform, slug in rows
        if platform and slug
    ]
    print(f"Found {len(payload)} verified ATS boards in {db_path.name}.")
    if not payload:
        return

    print("Uploading to Supabase in batches of 500...")
    total = store.upsert_ats_companies(payload)
    print(f"Done. {total} rows upserted.")

    remote = store.get_ats_companies()
    print(f"Supabase now tracks {len(remote)} ATS boards.")


if __name__ == "__main__":
    main()
