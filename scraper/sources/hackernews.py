"""Hacker News 'Who is hiring?' monthly thread -- official, free, public
Firebase API (no auth, no ToS restriction on this kind of read access).

Unlike the ATS sources, HN comments are free text with no structured
title/company split, so this source pre-filters itself (checks keywords
before returning anything) rather than relying solely on the downstream
filter.matches() call in run.py."""

import re
import html as html_lib
import concurrent.futures
from concurrent.futures import ThreadPoolExecutor

from scraper.sources.util import safe_get
from scraper.filter import _TITLE_PATTERNS, _NEGATIVE_PATTERNS, _SENIORITY_PATTERNS

SOURCE_NAME = "hackernews"
HN_BASE = "https://hacker-news.firebaseio.com/v0"


def _get_json(url):
    try:
        resp = safe_get(url)
        if resp.status_code != 200:
            return None
        return resp.json()
    except Exception:
        return None


def _find_latest_hiring_thread(limit):
    """whoishiring posts three thread types monthly (hiring / seeking work /
    freelancer); scan their recent submissions for the newest 'who is
    hiring' story. No hardcoded thread id, so this keeps working every month."""
    data = _get_json(f"{HN_BASE}/user/whoishiring.json")
    if not isinstance(data, dict):
        return None
    for item_id in (data.get("submitted") or [])[:limit]:
        item = _get_json(f"{HN_BASE}/item/{item_id}.json")
        if not item:
            continue
        title = (item.get("title") or "").lower()
        if item.get("type") == "story" and "who is hiring" in title:
            return item
    return None


def _clean_text(raw_html):
    if not raw_html:
        return ""
    text = re.sub(r"<p>", "\n\n", raw_html)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    return re.sub(r"[ \t]+", " ", text).strip()


def _extract_company(first_line):
    if "|" in first_line:
        company = first_line.split("|", 1)[0].strip()
    else:
        words = first_line.split()
        company = first_line.strip() if len(words) <= 5 else ""
    # Strip any parenthetical aside -- funding round, YC batch, a URL, etc.
    # (e.g. "Lantern ( Series A )", "Lago (https://getlago.com/)(YC S21)")
    company = re.sub(r"\([^)]*\)", "", company)
    company = re.sub(r"[^\w\s&.,'-]", "", company).strip()
    company = re.sub(r"\s+", " ", company)
    return company[:80]


def _find_role_line(text):
    """Scan line by line rather than the whole comment: HN hiring comments
    routinely list a company's *other* open roles (sales, senior positions,
    etc.) alongside a genuine entry-level engineering line in the same post.
    Checking negative keywords against the whole blob would let a "senior" or
    "sales" mention anywhere veto a real "Software Engineer Intern" line
    elsewhere in the same comment."""
    for line in text.split("\n"):
        line_l = line.lower().strip()
        if not line_l:
            continue
        if any(p.search(line_l) for p in _NEGATIVE_PATTERNS):
            continue
        if any(p.search(line_l) for p in _SENIORITY_PATTERNS):
            continue
        for pattern in _TITLE_PATTERNS:
            m = pattern.search(line_l)
            if m:
                return m.group(0)
    return ""


def _fetch_comment(comment_id):
    item = _get_json(f"{HN_BASE}/item/{comment_id}.json")
    if not item or item.get("dead") or item.get("deleted"):
        return None
    text = _clean_text(item.get("text", ""))
    if not text:
        return None

    role = _find_role_line(text)
    if not role:
        return None

    company = _extract_company(text.split("\n", 1)[0])
    if len(company) < 2:
        return None

    return {
        "source": SOURCE_NAME,
        "company": company,
        "title": role.title(),
        "location": "",
        "url": f"https://news.ycombinator.com/item?id={comment_id}",
        "description": text[:3000],
        "uid": f"hackernews:{comment_id}",
        "posted_at": str(item.get("time", "")),
    }


def fetch_jobs(*, limit=20):
    thread = _find_latest_hiring_thread(limit)
    if not thread:
        return []
    comment_ids = thread.get("kids", [])

    out = []
    with ThreadPoolExecutor(max_workers=20) as ex:
        futures = [ex.submit(_fetch_comment, cid) for cid in comment_ids]
        for fut in concurrent.futures.as_completed(futures):
            try:
                posting = fut.result()
            except Exception:
                posting = None
            if posting:
                out.append(posting)
    return out
