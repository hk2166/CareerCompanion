"""Public early-career and remote job feeds. Keep the original application links."""

import re
from html import unescape
from xml.etree import ElementTree

from scraper.sources.util import safe_get, normalize_date


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _listing(source, uid, title, company, url, posted_at, location, description=""):
    title, company, url = map(_text, (title, company, url))
    if not (uid and title and company and url.startswith(("https://", "http://"))):
        return None
    summary = unescape(re.sub(r"<[^>]+>", " ", _text(description)))
    return {"source": source, "uid": f"{source}:{uid}", "title": title, "company": company,
            "location": location, "url": url, "posted_at": normalize_date(posted_at),
            "description": " ".join(summary.split())[:5000]}


def _newest(rows, limit):
    unique = {}
    for row in rows:
        if row:
            unique.setdefault(row["uid"], row)
    return sorted(unique.values(), key=lambda r: r["posted_at"], reverse=True)[:limit]


def _simplify(repo, source, limit):
    if limit <= 0:
        return []
    response = safe_get(
        f"https://raw.githubusercontent.com/SimplifyJobs/{repo}/dev/.github/scripts/listings.json",
        timeout=(8, 45))
    response.raise_for_status()
    rows = []
    for job in response.json():
        if not isinstance(job, dict) or job.get("active") is not True or job.get("is_visible") is False:
            continue
        locations = job.get("locations") or []
        location = ", ".join(filter(None, map(_text, locations))) if isinstance(locations, list) else _text(locations)
        rows.append(_listing(source, job.get("id"), job.get("title"), job.get("company_name"),
                             job.get("url"), job.get("date_posted"), location))
    return _newest(rows, limit)


def internships(*, limit=250):
    return _simplify("Summer2027-Internships", "simplify_internships", limit)


def new_grads(*, limit=250):
    return _simplify("New-Grad-Positions", "simplify_grads", limit)


def remote_first(*, limit=100):
    if limit <= 0:
        return []
    rows = []
    for feed in ("entry-level", "internship"):
        response = safe_get(f"https://remotefirstjobs.com/rss/jobs/{feed}.rss")
        response.raise_for_status()
        for item in ElementTree.fromstring(response.content).findall(".//item"):
            title, _, company = _text(item.findtext("title")).rpartition(" at ")
            link = item.findtext("link")
            rows.append(_listing("remotefirst", item.findtext("guid") or link, title, company,
                                 link, item.findtext("pubDate"), "Remote", item.findtext("description")))
    return _newest(rows, limit)


def remote_jobs(*, limit=100):
    rows, seen = [], set()
    for offset in range(0, limit, 50):
        response = safe_get("https://remotejobs.org/api/v1/jobs", params={
            "category": "programming", "limit": min(50, limit - offset), "offset": offset})
        response.raise_for_status()
        payload = response.json()
        before = len(seen)
        for job in payload.get("data") or []:
            if not isinstance(job, dict) or not isinstance(job.get("company"), dict):
                continue
            row = _listing("remotejobs", job.get("id"), job.get("title"), job["company"].get("name"),
                           job.get("apply_url") or job.get("url"), job.get("posted_at"),
                           _text(job.get("location")) or "Remote", job.get("description"))
            if row and row["uid"] not in seen:
                seen.add(row["uid"])
                rows.append(row)
        if len(seen) == before or not (payload.get("pagination") or {}).get("has_more"):
            break
    return rows[:limit]


DEVELOPER_FEEDS = {
    "pythonjobs": ("https://www.python.org/jobs/feed/rss/", ", "),
    "golangprojects": ("https://www.golangprojects.com/rss.xml", " @ "),
    "fossjobs": ("https://www.fossjobs.net/rss/all/", " at "),
}


def developer_jobs(source, *, limit=25):
    """Read public board feeds. Skip entries without an identifiable employer."""
    if limit <= 0:
        return []
    url, separator = DEVELOPER_FEEDS[source]
    response = safe_get(url)
    response.raise_for_status()
    root = ElementTree.fromstring(response.content)
    if root.find("channel") is None:
        raise ValueError("Expected RSS")
    rows = []
    for item in root.findall("./channel/item"):
        heading = " ".join(unescape(_text(item.findtext("title"))).split())
        title, _, company = heading.rpartition(separator)
        description = _text(item.findtext("description"))
        first_line = description.partition("\n")[0]
        if source == "fossjobs":
            title = re.sub(r"^\[[^\]]+\]\s*", "", title)
            first_line = re.split(r"<br\s*/?>", first_line, 1, flags=re.I)[0]
            location = re.sub(r"<[^>]+>", "", first_line).removeprefix("Location:").strip()
        elif source == "golangprojects":
            location = first_line.partition(" - ")[0] if " - " in first_line else ""
        else:
            location = first_line if "<" not in first_line else ""
        link = _text(item.findtext("link"))
        rows.append(_listing(source, link, title, company, link, item.findtext("pubDate"),
                             unescape(location)[:180], description))
    return _newest(rows, limit)
