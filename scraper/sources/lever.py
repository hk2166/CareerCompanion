from scraper.sources.util import safe_get

SOURCE_NAME = "lever"


def fetch_jobs(slug):
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    try:
        resp = safe_get(url)
        if resp.status_code != 200:
            return []
        data = resp.json()
    except Exception:
        return []

    if not isinstance(data, list):
        return []

    out = []
    for j in data:
        try:
            categories = j.get("categories", {}) or {}
            out.append({
                "source": SOURCE_NAME,
                "company": slug,
                "title": j.get("text", ""),
                "location": categories.get("location", ""),
                "url": j.get("hostedUrl", ""),
                "description": j.get("descriptionPlain", "") or j.get("description", ""),
                "uid": f"lever:{j.get('id')}",
                "posted_at": str(j.get("createdAt", "")),
            })
        except Exception:
            continue
    return out


def verify_slug(slug):
    try:
        resp = safe_get(f"https://api.lever.co/v0/postings/{slug}?mode=json")
        if resp.status_code != 200:
            return False
        data = resp.json()
        return isinstance(data, list)
    except Exception:
        return False
