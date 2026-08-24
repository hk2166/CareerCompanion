from scraper.sources.util import safe_get

SOURCE_NAME = "ashby"


def fetch_jobs(slug):
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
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
                "company": slug,
                "title": j.get("title", ""),
                "location": j.get("location", ""),
                "url": j.get("jobUrl", ""),
                "description": j.get("descriptionPlain", "") or "",
                "uid": f"ashby:{j.get('id')}",
                "posted_at": j.get("publishedAt", ""),
            })
        except Exception:
            continue
    return out


def verify_slug(slug):
    try:
        resp = safe_get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
        if resp.status_code != 200:
            return False
        data = resp.json()
        return isinstance(data, dict) and "jobs" in data
    except Exception:
        return False
