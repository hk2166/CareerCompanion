"""Export the ats_companies table from Supabase to starter/ats_companies.csv."""

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, starter, store_supabase  # noqa: E402


def main():
    if config.storage_backend() != "supabase":
        sys.exit("Supabase is not configured (set SUPABASE_URL and SUPABASE_SERVICE_KEY in .env).")
    rows = store_supabase._select_all("ats_companies", "company_name,platform,slug", order="id")
    rows.sort(key=lambda r: (r.get("platform") or "", r.get("slug") or ""))
    starter.STARTER_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(starter.STARTER_FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["company_name", "platform", "slug"],
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} boards to {starter.STARTER_FILE}")


if __name__ == "__main__":
    main()
