#!/usr/bin/env python3
"""Add ATS company boards to Supabase, verifying each is live before inserting.

Use this to grow the list of Greenhouse / Lever / Ashby / Workable /
SmartRecruiters / Breezy boards the pipeline polls per company. It replaces the
old personal-use SQLite migration (scripts/migrate_ats_companies.py) when you
don't have that cache -- which is the normal case.

Give it a file with one `platform,slug` per line (an optional third
`company_name` column is allowed), or pass entries straight on the command line:

    python3 scripts/add_ats_companies.py boards.txt
    python3 scripts/add_ats_companies.py greenhouse:stripe lever:ramp ashby:openai

The slug is the company id in a board URL, e.g.
    boards.greenhouse.io/SLUG   jobs.lever.co/SLUG   jobs.ashbyhq.com/SLUG

Lines starting with # are ignored. Safe to re-run -- rows upsert on
(platform, slug). Requires SUPABASE_URL + SUPABASE_SERVICE_KEY in the env.
"""

import concurrent.futures
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import store  # noqa: E402
from scraper.sources import (  # noqa: E402
    greenhouse, lever, ashby, workable, smartrecruiters, breezy,
)

VERIFIERS = {
    "greenhouse": greenhouse.verify_slug,
    "lever": lever.verify_slug,
    "ashby": ashby.verify_slug,
    "workable": workable.verify_slug,
    "smartrecruiters": smartrecruiters.verify_slug,
    "breezy": breezy.verify_slug,
}


def parse_entry(raw):
    """'platform:slug' / 'platform,slug' / 'platform,slug,company' -> tuple."""
    raw = (raw or "").strip()
    if not raw or raw.startswith("#"):
        return None
    parts = [p.strip() for p in raw.replace(":", ",").split(",") if p.strip()]
    if len(parts) < 2:
        return None
    platform, slug = parts[0].lower(), parts[1]
    company = parts[2] if len(parts) > 2 else slug
    return (platform, slug, company)


def collect(args):
    entries = []
    for a in args:
        p = Path(a)
        if p.exists():
            for line in p.read_text().splitlines():
                e = parse_entry(line)
                if e:
                    entries.append(e)
        else:
            e = parse_entry(a)
            if e:
                entries.append(e)
    return entries


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    entries = collect(sys.argv[1:])
    unknown = sorted({p for p, _, _ in entries if p not in VERIFIERS})
    if unknown:
        print(f"Unknown platforms skipped: {', '.join(unknown)}")
        print(f"Supported: {', '.join(VERIFIERS)}")
    entries = [e for e in entries if e[0] in VERIFIERS]
    if not entries:
        print("No valid entries to add.")
        return

    print(f"Verifying {len(entries)} boards...")

    def check(entry):
        platform, slug, _ = entry
        try:
            return entry, VERIFIERS[platform](slug)
        except Exception:
            return entry, False

    verified = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        for (platform, slug, company), ok in pool.map(check, entries):
            print(f"  {'OK ' if ok else '-- '}{platform}:{slug}")
            if ok:
                verified.append({"company_name": company,
                                 "platform": platform, "slug": slug})

    if not verified:
        print("Nothing verified as a live board; nothing added.")
        return

    store.upsert_ats_companies(verified)
    total = len(store.get_ats_companies())
    print(f"\nAdded/updated {len(verified)} verified boards. "
          f"Supabase now tracks {total} ATS boards.")


if __name__ == "__main__":
    main()
