"""Tracks engineering/startup newsletters and Substacks (config.NEWSLETTER_FEEDS) for
hiring-announcement mentions.

Unlike the ATS/job-board sources, a newsletter issue is free-text prose, not
a structured job posting -- there's no reliable way to extract a clean
company name from it. So this doesn't try: it flags newsletter issues that
mention hiring language ("we're hiring", "open role", ...) near a engineering/startup
keyword, using the matched sentence as the posting "title" (so it flows
through the same filter.matches() pipeline as every other source) and the
newsletter issue's own URL as the posting URL -- you read the actual
announcement yourself. Best-effort, same spirit as sources/hackernews.py's
line-scan for HN's free-text "who is hiring" comments.

Empty by default. Populate config.NEWSLETTER_FEEDS with RSS feed URLs to
enable this source -- most Substacks serve one at
<publication>.substack.com/feed.
"""

import re
import xml.etree.ElementTree as ET

from scraper.sources.util import safe_get
from scraper.filter import _TITLE_PATTERNS, _NEGATIVE_PATTERNS, _SENIORITY_PATTERNS
from scraper.keywords import NEWSLETTER_FEEDS

SOURCE_NAME = "newsletter"

_ATOM_NS = "{http://www.w3.org/2005/Atom}"
_CONTENT_NS = "{http://purl.org/rss/1.0/modules/content/}"

HIRING_SIGNAL_RE = re.compile(
    r"\b(we'?re hiring|we are hiring|is hiring|now hiring|open role|"
    r"open roles|open position|open positions|join (?:our|the) team|"
    r"we'?re looking for|hiring for)\b",
    re.IGNORECASE,
)


def _strip_html(raw):
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", text).strip()


def _find_matching_snippet(text):
    """Scan roughly sentence-by-sentence for a engineering/startup keyword hit that
    isn't vetoed by NEGATIVE_KEYWORDS/SENIORITY_NEGATIVE_KEYWORDS -- mirrors
    sources/hackernews.py's per-line scan, adapted for prose."""
    for chunk in re.split(r"(?<=[.!?])\s+|\n+", text):
        chunk_l = chunk.lower().strip()
        if not chunk_l:
            continue
        if any(p.search(chunk_l) for p in _NEGATIVE_PATTERNS):
            continue
        if any(p.search(chunk_l) for p in _SENIORITY_PATTERNS):
            continue
        for pattern in _TITLE_PATTERNS:
            if pattern.search(chunk_l):
                return chunk.strip()[:200]
    return ""


def _parse_feed(xml_text):
    out = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out

    items = root.findall(".//item") or root.findall(f".//{_ATOM_NS}entry")
    for item in items:
        title = (item.findtext("title") or item.findtext(f"{_ATOM_NS}title") or "").strip()

        link = (item.findtext("link") or item.findtext("guid") or "").strip()
        if not link:
            link_el = item.find(f"{_ATOM_NS}link")
            link = link_el.get("href", "") if link_el is not None else ""

        raw_content = (
            item.findtext(f"{_CONTENT_NS}encoded")
            or item.findtext("description")
            or item.findtext(f"{_ATOM_NS}summary")
            or ""
        )
        content = _strip_html(raw_content)
        pub_date = item.findtext("pubDate") or item.findtext(f"{_ATOM_NS}published") or ""

        if not (HIRING_SIGNAL_RE.search(content) or HIRING_SIGNAL_RE.search(title)):
            continue

        snippet = _find_matching_snippet(content) or _find_matching_snippet(title)
        if not snippet:
            continue

        out.append({
            "source": SOURCE_NAME,
            "company": "",  # best-effort -- no reliable single-company extraction from prose
            "title": snippet,
            "location": "",
            "url": link,
            "description": f"[from newsletter issue: {title}] {content}"[:3000],
            "uid": f"newsletter:{link or title}",
            "posted_at": pub_date,
        })
    return out


def fetch_jobs():
    out = []
    for feed_url in NEWSLETTER_FEEDS:
        try:
            resp = safe_get(feed_url)
            if resp.status_code != 200:
                continue
            out.extend(_parse_feed(resp.text))
        except Exception:
            continue
    return out
