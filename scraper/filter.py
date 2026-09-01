import re
from scraper.keywords import (
    TITLE_KEYWORDS, NEGATIVE_KEYWORDS, ENTRY_LEVEL_SIGNALS,
    DESCRIPTION_FALLBACK_KEYWORDS,
)


def _compile(keywords):
    # \b...\b so "engineer" doesn't accidentally match inside a longer word,
    # and multi-word phrases like "cold email" match as whole phrases.
    return [re.compile(r"\b" + re.escape(kw.lower()) + r"\b") for kw in keywords]


_TITLE_PATTERNS = _compile(TITLE_KEYWORDS)
_NEGATIVE_PATTERNS = _compile(NEGATIVE_KEYWORDS)
_ENTRY_PATTERNS = _compile(ENTRY_LEVEL_SIGNALS)
_DESC_PATTERNS = _compile(DESCRIPTION_FALLBACK_KEYWORDS)


def matches(title, description=""):
    """Return True if this posting is a GTM Engineer / growth-engineering /
    RevOps-engineering role (or close adjacent), regardless of seniority or
    experience required -- this is a cold-outreach signal tool, so a senior
    or highly-technical posting is just as valid a target as a junior one.
    NEGATIVE_KEYWORDS (genuinely unrelated software/data/QA engineering
    roles) is the only hard exclude."""
    title_l = (title or "").lower()
    desc_l = (description or "").lower()

    if any(p.search(title_l) for p in _NEGATIVE_PATTERNS):
        return False

    title_hit = any(p.search(title_l) for p in _TITLE_PATTERNS)
    desc_fallback_hit = bool(desc_l) and any(p.search(desc_l) for p in _DESC_PATTERNS)
    return title_hit or desc_fallback_hit


def seniority_signal(title):
    """Tag (not a filter) -- 'junior/entry' if the title explicitly says so,
    else '' (most genuine junior postings don't spell it out)."""
    title_l = (title or "").lower()
    return "junior/entry" if any(p.search(title_l) for p in _ENTRY_PATTERNS) else ""
