import re
from scraper.sources.util import safe_get

SOURCE_NAME = "themuse"

# Public, documented, no-key API (https://www.themuse.com/developers/api/v2).
# The level filter is the killer feature here: it serves Entry Level and
# Internship roles pre-filtered, which is exactly this tool's mission.
# Confirmed live: level="Entry Level" returns e.g. "New Graduate Engineer,
# Software" at SpaceX. Our own filter.py still runs on top.
API_URL = "https://www.themuse.com/api/public/jobs"

CATEGORIES = ["Software Engineering", "Data Science", "Data and Analytics"]
LEVELS = ["Entry Level", "Internship"]
PAGES_PER_QUERY = 2  # 20 results/page; 2 pages x 3 categories x 2 levels ~ 240 max


def _strip_html(raw):
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", text).strip()


def fetch_jobs(*, limit=PAGES_PER_QUERY):
    out, seen = [], set()
    for category in CATEGORIES:
        for level in LEVELS:
            previous = None
            for page in range(limit):
                try:
                    resp = safe_get(API_URL, params={
                        "category": category, "level": level, "page": page})
                    if resp.status_code != 200:
                        break
                    results = resp.json().get("results", [])
                except Exception:
                    break
                if not results or results == previous:
                    break
                previous = results
                for j in results:
                    if not isinstance(j, dict) or j.get("id") in seen:
                        continue
                    seen.add(j.get("id"))
                    try:
                        locations = ", ".join(
                            l.get("name", "") for l in (j.get("locations") or []))
                        out.append({
                            "source": SOURCE_NAME,
                            "company": (j.get("company") or {}).get("name", ""),
                            "title": j.get("name", ""),
                            "location": locations,
                            "url": (j.get("refs") or {}).get("landing_page", ""),
                            "description": _strip_html(j.get("contents", ""))[:5000],
                            "uid": f"themuse:{j.get('id')}",
                            "posted_at": j.get("publication_date", ""),
                        })
                    except Exception:
                        continue
    return out
