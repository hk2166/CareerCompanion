import re
from scraper.keywords import (
    TITLE_KEYWORDS, NEGATIVE_KEYWORDS, SENIORITY_NEGATIVE_KEYWORDS,
    INTERNSHIP_SIGNALS, ENTRY_LEVEL_SIGNALS, DESCRIPTION_FALLBACK_KEYWORDS,
    ROLE_TRACKS, REMOTE_SIGNALS, INDIA_SIGNALS, MAX_YEARS_EXPERIENCE,
)


def _compile(keywords):
    # \b...\b so "engineer" doesn't accidentally match inside a longer word,
    # and multi-word phrases like "machine learning engineer" match as whole
    # phrases.
    return [re.compile(r"\b" + re.escape(kw.lower()) + r"\b") for kw in keywords]


_TITLE_PATTERNS = _compile(TITLE_KEYWORDS)
_NEGATIVE_PATTERNS = _compile(NEGATIVE_KEYWORDS)
_SENIORITY_PATTERNS = _compile(SENIORITY_NEGATIVE_KEYWORDS)
_INTERNSHIP_PATTERNS = _compile(INTERNSHIP_SIGNALS)
_ENTRY_PATTERNS = _compile(ENTRY_LEVEL_SIGNALS)
_DESC_PATTERNS = _compile(DESCRIPTION_FALLBACK_KEYWORDS)
_REMOTE_PATTERNS = _compile(REMOTE_SIGNALS)
_INDIA_PATTERNS = _compile(INDIA_SIGNALS)

# Track name -> compiled patterns, kept in the priority order declared in
# keywords.ROLE_TRACKS (robotics/ai_ml/data before dev, so the most specific
# track wins the resume assignment).
_TRACK_PATTERNS = [(name, _compile(kws)) for name, kws in ROLE_TRACKS]

_YEARS_RANGE_RE = re.compile(r"\b(\d{1,2})\s*(?:\+|[-–—]\s*\d{1,2})?\s*years?\b", re.IGNORECASE)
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


def matches(title, description="", *, max_years=MAX_YEARS_EXPERIENCE):
    """Return True if this posting is an early-career (intern / new-grad /
    entry / junior) engineering role the candidate would apply to. A senior/leadership
    title, an off-track role (sales/QA/PM/...), or a stated experience
    requirement above the experience limit all hard-exclude, even over a title
    hit -- this is meant to be a focused, high-signal list, not a wide net."""
    title_l = (title or "").lower()
    desc_l = (description or "").lower()

    if any(p.search(title_l) for p in _SENIORITY_PATTERNS):
        return False
    if any(p.search(title_l) for p in _NEGATIVE_PATTERNS):
        return False

    title_hit = any(p.search(title_l) for p in _TITLE_PATTERNS)
    desc_fallback_hit = bool(desc_l) and any(p.search(desc_l) for p in _DESC_PATTERNS)
    if not (title_hit or desc_fallback_hit):
        return False

    min_years = extract_min_years_required(description)
    if min_years is not None and min_years > max_years:
        return False

    return True


def role_category(title, description=""):
    """Which of the candidate's five resume tracks fits this posting best:
    'robotics' | 'ai_ml' | 'data' | 'startup' | 'dev'. Checks the title first
    (in ROLE_TRACKS priority order, so the most specific track wins), then the
    description as a fallback, and defaults to 'dev' -- the broadest track --
    when nothing more specific matches. Drives which resume/profile the drafter
    writes from (see app/profiles.py)."""
    title_l = (title or "").lower()
    for name, patterns in _TRACK_PATTERNS:
        if any(p.search(title_l) for p in patterns):
            return name
    desc_l = (description or "").lower()
    if desc_l:
        for name, patterns in _TRACK_PATTERNS:
            if any(p.search(desc_l) for p in patterns):
                return name
    return "dev"


def seniority_signal(title, description=""):
    """Tag (not a filter): 'internship' if it reads as an intern/co-op role,
    'entry/new-grad' if it flags junior/entry/graduate, else '' (most genuine
    entry postings don't spell it out)."""
    blob = f"{(title or '').lower()} {(description or '').lower()}"
    if any(p.search(blob) for p in _INTERNSHIP_PATTERNS):
        return "internship"
    if any(p.search(blob) for p in _ENTRY_PATTERNS):
        return "entry/new-grad"
    return ""


def location_signal(location, title="", description=""):
    """Tag (not a filter by itself): 'remote', 'india', 'remote (india)', or
    '' when neither is detectable. The optional LOCATION_MODE filter in
    app/pipeline.py reads this; on its own it only annotates."""
    blob = f"{(location or '').lower()} {(title or '').lower()} {(description or '').lower()}"
    # Remote is judged on location + title when a location is stated: body
    # text like "this role is not remote" would otherwise tag onsite jobs.
    remote_blob = (blob if not (location or "").strip()
                   else f"{location.lower()} {(title or '').lower()}")
    is_remote = any(p.search(remote_blob) for p in _REMOTE_PATTERNS)
    is_india = any(p.search(blob) for p in _INDIA_PATTERNS)
    if is_remote and is_india:
        return "remote (india)"
    if is_remote:
        return "remote"
    if is_india:
        return "india"
    return ""
