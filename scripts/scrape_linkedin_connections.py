#!/usr/bin/env python3
"""Save your LinkedIn connections to data/linkedin_connections.csv and flag founders / CXOs.

First run:  python scripts/scrape_linkedin_connections.py --login
Then:       python scripts/scrape_linkedin_connections.py
Re-filter:  python scripts/scrape_linkedin_connections.py --rescore   (no browser)
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scraper.linkedin_scraper import DEFAULT_ROLES, OUT_CSV, load_rows, rescore, scrape


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--login", action="store_true", help="only sign in and save the session")
    ap.add_argument("--headless", action="store_true", help="no browser window (needs a saved session)")
    ap.add_argument("--limit", type=int, help="stop after this many connections")
    ap.add_argument("--rescore", action="store_true",
                    help="re-apply --roles to the existing CSV without opening LinkedIn")
    ap.add_argument("--roles", default=",".join(DEFAULT_ROLES),
                    help="comma-separated headline keywords to flag")
    args = ap.parse_args()

    roles = [r.strip() for r in args.roles.split(",") if r.strip()]
    if args.rescore:
        rescore(roles)
    else:
        asyncio.run(scrape(roles=roles, limit=args.limit,
                           headless=args.headless, login_only=args.login))
        if args.login:
            return

    rows = load_rows()
    matched = [r for r in rows if r["role_match"]]
    print(f"\n{len(rows)} connections in {OUT_CSV}")
    print(f"{len(matched)} have a headline matching: {', '.join(roles)}")
    for r in matched[:15]:
        print(f"  {r['name']} -- {r['headline'][:90]}")


if __name__ == "__main__":
    main()
