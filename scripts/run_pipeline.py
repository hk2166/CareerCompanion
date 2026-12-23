#!/usr/bin/env python3
"""Run the pipeline from the command line instead of the dashboard button.

    python3 scripts/run_pipeline.py                  # full pass
    python3 scripts/run_pipeline.py --limit 10       # enrich 10 new companies
    python3 scripts/run_pipeline.py --no-draft       # fetch + enrich only
    python3 scripts/run_pipeline.py --fetch-only     # no credits spent

Never sends email -- drafts still land in the review queue.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.pipeline import run_pipeline  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int,
                    help="override Settings for new companies to enrich (0 skips lookup)")
    ap.add_argument("--no-draft", action="store_true", help="skip DeepSeek drafting")
    ap.add_argument("--fetch-only", action="store_true",
                    help="fetch and store jobs only, no enrichment or drafting")
    args = ap.parse_args()
    if args.limit is not None and args.limit < 0:
        ap.error("--limit cannot be negative")

    summary = run_pipeline(
        do_enrich=not args.fetch_only,
        do_draft=not (args.no_draft or args.fetch_only),
        company_limit=args.limit,
    )

    print("\n" + "=" * 56)
    for key, value in summary.items():
        print(f"{key.replace('_', ' ').title():<22}: {value}")
    print("=" * 56)
    print("Drafts are awaiting review at /drafts -- nothing was sent.")


if __name__ == "__main__":
    main()
