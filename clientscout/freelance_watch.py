#!/usr/bin/env python3
"""Monitor freelance projects matching your skills -- READ ONLY.

Pulls active projects from Freelancer.com's public API for your search terms
and writes a ranked shortlist to review. It NEVER submits a proposal: automated
bidding violates freelance-platform ToS and gets accounts banned. You open the
link and write every proposal yourself.

    python3 clientscout/freelance_watch.py "python automation"
    python3 clientscout/freelance_watch.py "data analysis" "web scraping" --min-budget 3000

Upwork and Fiverr are intentionally not here -- neither offers a legal read
API for this, and proposals must be manual anyway.
"""

import argparse
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

LEADS_DIR = Path(__file__).resolve().parent / "leads"
API = "https://www.freelancer.com/api/projects/0.1/projects/active/"

# Your sweet spots -- a project mentioning these gets ranked higher.
SKILL_HINTS = ["python", "fastapi", "automation", "scraping", "data", "pandas",
               "dashboard", "excel", "api", "react", "typescript", "opencv",
               "machine learning", "ml", "pytorch", "rag", "llm", "arduino",
               "esp32", "pcb", "matlab", "cad", "web"]


def fetch(query, limit=40):
    r = requests.get(API, params={"query": query, "limit": limit,
                                  "job_details": "true", "full_description": "true"},
                     headers={"User-Agent": "clientscout/0.1"}, timeout=25)
    r.raise_for_status()
    return r.json().get("result", {}).get("projects", []) or []


def _score(p):
    text = f"{p.get('title','')} {p.get('preview_description','')}".lower()
    return sum(1 for h in SKILL_HINTS if h in text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("queries", nargs="+", help="search terms")
    ap.add_argument("--min-budget", type=float, default=0, help="min budget in project currency")
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args()

    seen, rows = set(), []
    for q in args.queries:
        try:
            projects = fetch(q, args.limit)
        except Exception as e:
            print(f"  ! '{q}' failed: {e}")
            continue
        print(f"  {q}: {len(projects)} active")
        for p in projects:
            pid = p.get("id")
            if pid in seen:
                continue
            seen.add(pid)
            b = p.get("budget", {}) or {}
            if (b.get("minimum") or 0) < args.min_budget:
                continue
            rows.append({
                "title": p.get("title", ""),
                "score": _score(p),
                "budget": f"{b.get('minimum','?')}-{b.get('maximum','?')} {(p.get('currency') or {}).get('code','')}",
                "bids": (p.get("bid_stats") or {}).get("bid_count", "?"),
                "url": f"https://www.freelancer.com/projects/{p.get('seo_url','')}"
                       if p.get("seo_url") else f"https://www.freelancer.com/projects/{pid}",
                "desc": (p.get("preview_description", "") or "")[:180],
            })

    rows.sort(key=lambda r: (-r["score"], r["bids"] if isinstance(r["bids"], int) else 999))
    LEADS_DIR.mkdir(exist_ok=True)
    path = LEADS_DIR / "freelance_shortlist.md"
    with open(path, "w") as f:
        f.write("# Freelance shortlist (review + bid manually)\n\n")
        f.write("Ranked by skill fit, then fewest existing bids (less competition). "
                "Open the link and write your own proposal. Start with small "
                "fixed-price jobs to build reviews. **Never** auto-bid.\n\n")
        for r in rows[:30]:
            f.write(f"### {r['title']}  ·  fit {r['score']}\n")
            f.write(f"- 💰 {r['budget']}  ·  {r['bids']} bids so far\n")
            f.write(f"- {r['url']}\n- {r['desc']}\n\n")

    print(f"\nWrote {min(len(rows),30)} of {len(rows)} matching projects -> {path}")
    print("Review and bid manually. Nothing was submitted.")


if __name__ == "__main__":
    main()
