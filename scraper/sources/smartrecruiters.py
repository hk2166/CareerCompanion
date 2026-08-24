from scraper.sources.util import safe_get

SOURCE_NAME = "smartrecruiters"


def fetch_jobs(slug):
    """Returns a list of normalized postings for a SmartRecruiters company
    identifier. Returns [] on any failure -- never raises.

    Note: the postings-list endpoint doesn't include full job descriptions
    (that needs a second per-posting call we deliberately skip for speed),
    so filtering here relies on title matching -- same primary path the
    other sources use anyway."""
    url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
    try:
        resp = safe_get(url)
        if resp.status_code != 200:
            return []
        data = resp.json()
    except Exception:
        return []

    jobs = data.get("content", []) if isinstance(data, dict) else []
    out = []
    for j in jobs:
        try:
            location = j.get("location") or {}
            loc_parts = [location.get("city", ""), location.get("region", ""), location.get("country", "")]
            loc = ", ".join(p for p in loc_parts if p) or ("Remote" if location.get("remote") else "")
            company = (j.get("company") or {}).get("name") or slug
            out.append({
                "source": SOURCE_NAME,
                "company": company,
                "title": j.get("name", ""),
                "location": loc,
                "url": j.get("postingUrl") or j.get("applyUrl", ""),
                "description": "",
                "uid": f"smartrecruiters:{j.get('id')}",
                "posted_at": j.get("releasedDate", ""),
            })
        except Exception:
            continue
    return out


def verify_slug(slug):
    """Returns True if this slug is a valid SmartRecruiters company
    identifier WITH at least one open posting.

    SmartRecruiters' public postings endpoint returns HTTP 200 with an
    empty result for ANY slug, real or fake -- confirmed live, a made-up
    slug returns the exact same {"totalFound":0,"content":[]} shape as a
    real company. The public careers.smartrecruiters.com/{slug} page
    can't distinguish them either -- both real and fake slugs silently
    redirect to the generic job-search homepage. A non-empty postings
    list is the only signal that actually proves a slug is real, so
    that's the bar here. Trade-off: a real company with zero open roles
    at discovery time won't be detected -- same failure mode every other
    source already has when a company isn't hiring right now, just
    unavoidable here since there's no "board exists" check to fall back
    on the way there is for greenhouse/lever/ashby/workable/breezy."""
    try:
        resp = safe_get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings")
        if resp.status_code != 200:
            return False
        data = resp.json()
        return isinstance(data, dict) and bool(data.get("content"))
    except Exception:
        return False
