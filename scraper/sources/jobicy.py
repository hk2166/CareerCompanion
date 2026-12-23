from scraper.sources.util import safe_get

SOURCE_NAME = "jobicy"

# Public, documented, no-auth API (https://jobicy.com/jobs-rss-feed).
# industry=dev confirmed live to return software/ML engineering listings
# (retuned from the GTM-era industry=marketing) -- our own filter.py still
# does the real relevance filtering on top.
API_URL = "https://jobicy.com/api/v2/remote-jobs"


def _fetch(params):
    try:
        resp = safe_get(API_URL, params=params)
        if resp.status_code != 200:
            return []
        data = resp.json()
    except Exception:
        return []
    return data.get("jobs", []) if isinstance(data, dict) else []


def fetch_jobs(*, limit=100):
    jobs, seen = [], set()
    for industry in ("dev", "data-science"):
        for j in _fetch({"count": limit, "industry": industry})[:limit]:
            jid = j.get("id") if isinstance(j, dict) else None
            if jid is None or jid in seen:
                continue
            seen.add(jid)
            jobs.append(j)
    out = []
    for j in jobs:
        if not isinstance(j, dict) or "id" not in j:
            continue
        try:
            out.append({
                "source": SOURCE_NAME,
                "company": j.get("companyName", ""),
                "title": j.get("jobTitle", ""),
                "location": j.get("jobGeo", ""),
                "url": j.get("url", ""),
                "description": j.get("jobDescription", "") or "",
                "uid": f"jobicy:{j.get('id')}",
                "posted_at": j.get("pubDate", ""),
            })
        except Exception:
            continue
    return out
