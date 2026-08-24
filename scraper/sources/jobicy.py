from scraper.sources.util import safe_get

SOURCE_NAME = "jobicy"

# Public, documented, no-auth API (https://jobicy.com/jobs-rss-feed).
# industry=marketing is the one query param confirmed live to actually
# narrow results (covers Jobicy's "Marketing & Sales" + Business
# Development listings) -- our own filter.py still does the real relevance
# filtering on top.
API_URL = "https://jobicy.com/api/v2/remote-jobs"


def fetch_jobs():
    try:
        resp = safe_get(API_URL, params={"count": 100, "industry": "marketing"})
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
