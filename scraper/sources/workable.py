from scraper.sources.util import safe_get

SOURCE_NAME = "workable"


def fetch_jobs(slug):
    """Returns a list of normalized postings for a Workable account subdomain.
    Returns [] on any failure -- never raises."""
    url = f"https://apply.workable.com/api/v1/widget/accounts/{slug}"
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
            location = j.get("location") or {}
            loc_parts = [location.get("city", ""), location.get("region", ""), location.get("country", "")]
            loc = ", ".join(p for p in loc_parts if p) or ("Remote" if location.get("telecommuting") else "")
            out.append({
                "source": SOURCE_NAME,
                "company": data.get("name") or slug,
                "title": j.get("title", ""),
                "location": loc,
                "url": j.get("url") or j.get("shortlink", ""),
                "description": j.get("description", "") or "",
                "uid": f"workable:{j.get('id') or j.get('shortcode')}",
                "posted_at": j.get("published_on", ""),
            })
        except Exception:
            continue
    return out


def verify_slug(slug):
    """Returns True if this slug is a valid, active Workable account."""
    try:
        resp = safe_get(f"https://apply.workable.com/api/v1/widget/accounts/{slug}")
        if resp.status_code != 200:
            return False
        data = resp.json()
        return isinstance(data, dict) and "jobs" in data
    except Exception:
        return False
