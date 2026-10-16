import html
from scraper.sources.util import safe_get

SOURCE_NAME = "remoteok"

# RemoteOK's plain /api only returns the latest ~100 postings across all
# categories. Tag-filtered endpoints return a different latest-~100 window
# specific to that tag -- combining them roughly triples unique coverage.
# Tags retuned for the early-career engineering mission (the old GTM-era
# sales/marketing/growth tags fetched exactly the roles the filter rejects).
TAGS = ["dev", "engineer", "python", "javascript", "data science", "machine learning"]


def _fetch(url):
    try:
        resp = safe_get(url)
        if resp.status_code != 200:
            return []
        data = resp.json()
    except Exception:
        return []
    return data if isinstance(data, list) else []


def _normalize(raw_jobs):
    out = []
    for j in raw_jobs:
        if not isinstance(j, dict) or "id" not in j:
            continue
        try:
            out.append({
                "source": SOURCE_NAME,
                "company": html.unescape(j.get("company") or ""),
                "title": html.unescape(j.get("position") or ""),
                "location": html.unescape(j.get("location") or ""),
                "url": j.get("url") or j.get("apply_url", ""),
                "description": j.get("description", ""),
                "uid": f"remoteok:{j.get('id')}",
                "posted_at": j.get("date", ""),
            })
        except Exception:
            continue
    return out


def fetch_jobs():
    seen_ids = set()
    all_raw = []

    for raw in _fetch("https://remoteok.com/api"):
        if isinstance(raw, dict) and raw.get("id") not in seen_ids:
            seen_ids.add(raw.get("id"))
            all_raw.append(raw)

    for tag in TAGS:
        for raw in _fetch(f"https://remoteok.com/api?tags={tag}"):
            if isinstance(raw, dict) and raw.get("id") not in seen_ids:
                seen_ids.add(raw.get("id"))
                all_raw.append(raw)

    return _normalize(all_raw)
