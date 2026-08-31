import xml.etree.ElementTree as ET
from scraper.sources.util import safe_get

SOURCE_NAME = "weworkremotely"

# Engineering categories (retuned from the old GTM-era sales/marketing feeds).
FEEDS = [
    "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-front-end-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
    "https://weworkremotely.com/categories/all-other-remote-jobs.rss",
]


def _parse_feed(xml_text):
    out = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out

    for item in root.findall(".//item"):
        try:
            title_raw = (item.findtext("title") or "").strip()
            company, _, position = title_raw.partition(":")
            company = company.strip()
            position = position.strip() or title_raw
            link = (item.findtext("link") or item.findtext("guid") or "").strip()
            description = item.findtext("description") or ""
            pub_date = item.findtext("pubDate") or ""

            out.append({
                "source": SOURCE_NAME,
                "company": company,
                "title": position,
                "location": (item.findtext("region") or ""),
                "url": link,
                "description": description,
                "uid": f"wwr:{link}",
                "posted_at": pub_date,
            })
        except Exception:
            continue
    return out


def fetch_jobs():
    out = []
    for feed_url in FEEDS:
        try:
            resp = safe_get(feed_url)
            if resp.status_code != 200:
                continue
            out.extend(_parse_feed(resp.text))
        except Exception:
            continue
    return out
