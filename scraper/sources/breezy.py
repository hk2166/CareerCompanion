from scraper.sources.util import safe_get

SOURCE_NAME = "breezy"


def fetch_jobs(slug):
    """Returns a list of normalized postings for a Breezy HR company slug.
    Returns [] on any failure -- never raises. Public, no-auth JSON feed
    (confirmed via https://developer.breezy.hr/reference/customer-guide --
    distinct from Breezy's authenticated v3 REST API)."""
    url = f"https://{slug}.breezy.hr/json?verbose=true"
    try:
        resp = safe_get(url)
        if resp.status_code != 200:
            return []
        data = resp.json()
    except Exception:
        return []

    jobs = data if isinstance(data, list) else []
    out = []
    for j in jobs:
        try:
            out.append({
                "source": SOURCE_NAME,
                "company": (j.get("company") or {}).get("name") or slug,
                "title": j.get("name", ""),
                "location": (j.get("location") or {}).get("name", ""),
                "url": j.get("url", ""),
                "description": j.get("description", "") or "",
                "uid": f"breezy:{j.get('id')}",
                "posted_at": j.get("published_date", ""),
            })
        except Exception:
            continue
    return out


def verify_slug(slug):
    """Returns True if this slug is a valid, active Breezy HR board."""
    try:
        resp = safe_get(f"https://{slug}.breezy.hr/json")
        if resp.status_code != 200:
            return False
        data = resp.json()
        return isinstance(data, list)
    except Exception:
        return False
