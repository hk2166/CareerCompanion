import re
from scraper.sources.util import safe_get

SOURCE_NAME = "arbeitnow"

# Public, free, no-key API (https://www.arbeitnow.com/api). Germany-heavy
# board but carries a steady stream of remote/visa-sponsored engineering
# roles; filter.py does the relevance filtering, and non-English titles
# simply won't match the keyword list -- harmless.
API_URL = "https://www.arbeitnow.com/api/job-board-api"
PAGES = 2  # ~100 postings/page


def _strip_html(raw):
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", text).strip()


def fetch_jobs(*, limit=PAGES):
    out, seen = [], set()
    for page in range(1, limit + 1):
        try:
            resp = safe_get(API_URL, params={"page": page})
            if resp.status_code != 200:
                break
            rows = resp.json().get("data", [])
        except Exception:
            break
        if not rows:
            break
        previous = len(seen)
        for j in rows:
            if not isinstance(j, dict) or j.get("slug") in seen:
                continue
            seen.add(j.get("slug"))
            try:
                location = j.get("location", "") or ""
                if j.get("remote"):
                    location = f"Remote{f' ({location})' if location else ''}"
                out.append({
                    "source": SOURCE_NAME,
                    "company": j.get("company_name", ""),
                    "title": j.get("title", ""),
                    "location": location,
                    "url": j.get("url", ""),
                    "description": _strip_html(j.get("description", ""))[:5000],
                    "uid": f"arbeitnow:{j.get('slug')}",
                    "posted_at": str(j.get("created_at", "")),
                })
            except Exception:
                continue
        if len(seen) == previous:
            break  # the server may repeat the final page
    return out
