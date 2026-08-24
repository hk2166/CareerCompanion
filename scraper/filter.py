import re
from scraper.keywords import (
    TITLE_KEYWORDS, NEGATIVE_KEYWORDS, SENIORITY_NEGATIVE_KEYWORDS,
    ENTRY_LEVEL_SIGNALS, GRIND_RISK_KEYWORDS, DESCRIPTION_FALLBACK_KEYWORDS,
    HEAVY_CODE_SIGNALS, MAX_YEARS_EXPERIENCE,
)


def _compile(keywords):
    # \b...\b so "engineer" doesn't accidentally match inside a longer word,
    # and multi-word phrases like "cold email" match as whole phrases.
    return [re.compile(r"\b" + re.escape(kw.lower()) + r"\b") for kw in keywords]


_TITLE_PATTERNS = _compile(TITLE_KEYWORDS)
_NEGATIVE_PATTERNS = _compile(NEGATIVE_KEYWORDS)
_SENIORITY_PATTERNS = _compile(SENIORITY_NEGATIVE_KEYWORDS)
_ENTRY_PATTERNS = _compile(ENTRY_LEVEL_SIGNALS)
_GRIND_PATTERNS = _compile(GRIND_RISK_KEYWORDS)
_DESC_PATTERNS = _compile(DESCRIPTION_FALLBACK_KEYWORDS)
_HEAVY_CODE_PATTERNS = _compile(HEAVY_CODE_SIGNALS)

_YEARS_RANGE_RE = re.compile(r"\b(\d{1,2})\s*(?:\+|-\s*\d{1,2})?\s*years?\b", re.IGNORECASE)
_EXPERIENCE_CONTEXT_RE = re.compile(r"experience|exp\.", re.IGNORECASE)


def extract_min_years_required(description):
    """Best-effort: scans for 'N+ years' / 'N-M years' phrases that sit near
    the word 'experience' and returns the lowest such N, or None if no clear
    years-of-experience requirement is stated. Not perfect -- job
    descriptions are free text -- but catches the common phrasings without
    tripping on unrelated mentions of "years" (company age, runway, etc.)."""
    if not description:
        return None
    candidates = []
    for m in _YEARS_RANGE_RE.finditer(description):
        window = description[max(0, m.start() - 40): m.end() + 40]
        if not _EXPERIENCE_CONTEXT_RE.search(window):
            continue
        candidates.append(int(m.group(1)))
    return min(candidates) if candidates else None


def matches(title, description=""):
    """Return True if this posting is a junior/entry-level, no-code/low-code
    GTM Engineer (or adjacent technical-GTM) role. NEGATIVE_KEYWORDS,
    SENIORITY_NEGATIVE_KEYWORDS, a stated experience requirement above
    MAX_YEARS_EXPERIENCE, a heavy-programming signal, and a grind-risk
    signal all hard-exclude, even over a title hit -- this is meant to be a
    small, high-quality list, not a wide net."""
    title_l = (title or "").lower()
    desc_l = (description or "").lower()

    if any(p.search(title_l) for p in _NEGATIVE_PATTERNS):
        return False
    if any(p.search(title_l) for p in _SENIORITY_PATTERNS):
        return False

    title_hit = any(p.search(title_l) for p in _TITLE_PATTERNS)
    desc_fallback_hit = desc_l and any(p.search(desc_l) for p in _DESC_PATTERNS)
    if not (title_hit or desc_fallback_hit):
        return False

    min_years = extract_min_years_required(description)
    if min_years is not None and min_years > MAX_YEARS_EXPERIENCE:
        return False

    if desc_l and any(p.search(desc_l) for p in _HEAVY_CODE_PATTERNS):
        return False

    if any(p.search(f"{title_l} {desc_l}") for p in _GRIND_PATTERNS):
        return False

    return True


def seniority_signal(title):
    """Tag (not a filter) -- 'junior/entry' if the title explicitly says so,
    else '' (most genuine junior postings don't spell it out)."""
    title_l = (title or "").lower()
    return "junior/entry" if any(p.search(title_l) for p in _ENTRY_PATTERNS) else ""
