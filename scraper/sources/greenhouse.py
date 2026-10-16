from scraper.sources.util import safe_get

SOURCE_NAME = "greenhouse"


def fetch_jobs(slug):
    """Returns a list of normalized postings for a Greenhouse board slug.
    Returns [] on any failure -- never raises."""
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    try:
        resp = safe_get(url)
        if resp.status_code != 200:
            return []
        data = resp.json()
    except Exception:
        return []

    jobs = data.get("jobs", []) if isinstance(data, dict) else []
    out = []
    for j in jobs:
        try:
            out.append({
                "source": SOURCE_NAME,
                "company": j.get("company_name") or slug,
                "title": j.get("title", ""),
                "location": (j.get("location") or {}).get("name", ""),
                "url": j.get("absolute_url", ""),
                "description": j.get("content", ""),
                "uid": f"greenhouse:{j.get('id')}",
                "posted_at": j.get("first_published") or j.get("updated_at", ""),
            })
        except Exception:
            continue
    return out


def verify_slug(slug):
    """Returns True if this slug is a valid, active Greenhouse board."""
    try:
        resp = safe_get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
        if resp.status_code != 200:
            return False
        data = resp.json()
        return isinstance(data, dict) and "jobs" in data
    except Exception:
        return False
