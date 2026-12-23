import re
from scraper.sources.util import safe_get

SOURCE_NAME = "himalayas"

# Public, free, no-key API (https://himalayas.app/jobs/api). Remote-only
# job board with a clean JSON feed (title, companyName, description,
# locationRestrictions, seniority, pubDate). filter.py does the relevance
# filtering on top.
API_URL = "https://himalayas.app/jobs/api"
LIMIT = 100


def _strip_html(raw):
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", text).strip()


def fetch_jobs(*, limit=LIMIT):
    try:
        resp = safe_get(API_URL, params={"limit": limit})
        if resp.status_code != 200:
            return []
        jobs = resp.json().get("jobs") or []
    except Exception:
        return []

    out = []
    for j in jobs[:limit]:
        if not isinstance(j, dict):
            continue
        try:
            url = j.get("applicationLink") or j.get("guid") or ""
            restrictions = ", ".join(j.get("locationRestrictions") or [])
            out.append({
                "source": SOURCE_NAME,
                "company": j.get("companyName", ""),
                "title": j.get("title", ""),
                "location": f"Remote{f' ({restrictions})' if restrictions else ''}",
                "url": url,
                "description": _strip_html(j.get("description", ""))[:5000],
                "uid": f"himalayas:{j.get('guid') or url}",
                "posted_at": str(j.get("pubDate", "")),
            })
        except Exception:
            continue
    return out
