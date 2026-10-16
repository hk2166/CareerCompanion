import html
from scraper.sources.util import safe_get

SOURCE_NAME = "remotive"

# Public, documented, no-auth API (https://remotive.com/api-documentation).
# Category/tag query params didn't narrow results when tested live, so this
# just pulls the full feed and lets filter.py do the relevance filtering,
# same approach as remoteok.py.
API_URL = "https://remotive.com/api/remote-jobs"


def fetch_jobs():
    try:
        resp = safe_get(API_URL)
        if resp.status_code != 200:
            return []
        data = resp.json()
    except Exception:
        return []

    jobs = data.get("jobs", []) if isinstance(data, dict) else []
    out = []
    for j in jobs:
        if not isinstance(j, dict) or "id" not in j:
            continue
        try:
            out.append({
                "source": SOURCE_NAME,
                "company": html.unescape(j.get("company_name") or ""),
                "title": html.unescape(j.get("title") or ""),
                "location": j.get("candidate_required_location", ""),
                "url": j.get("url", ""),
                "description": j.get("description", "") or "",
                "uid": f"remotive:{j.get('id')}",
                "posted_at": j.get("publication_date", ""),
            })
        except Exception:
            continue
    return out
