"""Read a LinkedIn profile's Experience and Education and decide whether the
person has finished a degree and has at least a year of real (non-internship)
work experience. Only what the profile shows is counted, and unclear dates are
read conservatively, so "qualifies" means verified, not guessed."""

import random
import re
from datetime import datetime

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_YEAR = r"((?:19|20)\d\d)"
# A LinkedIn date line: "Jun 2014 - Dec 2024 · 10 yrs 7 mos", "2026 – 2026", "Jan 2025 - Present".
_RANGE_LINE = re.compile(
    rf"^(?:{_MON}\s+)?{_YEAR}\s*[-–—]\s*(?:(present)|(?:{_MON}\s+)?{_YEAR})\s*(?:·.*)?$", re.I)
# A single-month role: "Oct 2025 · 1 mo".
_SINGLE_LINE = re.compile(rf"^{_MON}\s+{_YEAR}\s*·\s*\d+\s*mos?\b", re.I)
_INTERN = re.compile(r"\b(intern|internship|trainee|apprentice)\b", re.I)
_DEGREE = re.compile(
    r"\b(b\.?\s?tech|bachelor|b\.?e\.?|b\.?s\.?c?|bsc|bca|bba|b\.?com|b\.?a\.?|m\.?\s?tech|master|"
    r"m\.?s\.?c?|msc|mba|mca|ph\.?\s?d|doctor|post\s?graduate|pgdm)\b", re.I)
_INSTITUTION = re.compile(
    r"\b(universit|college|institute|iit|nit|iiit|bits|polytechnic|"
    r"school of (?:technology|engineering|business|management|computing))", re.I)
_SCHOOL_ONLY = re.compile(r"\b(high school|secondary|senior secondary|school diploma|cbse|icse)\b", re.I)
_STUDENT = re.compile(
    r"\b(student|undergrad(?:uate)?|pursuing|final[- ]year|fresher|aspiring|intern)\b", re.I)
_GRAD_YEAR = re.compile(r"(?:['’](\d\d)\b|\b(?:class|batch) of (20\d\d)\b)", re.I)


def _m(year, month):
    return int(year) * 12 + int(month) - 1


def _entries(text, now):
    """(start, end, context, ongoing, end_year, end_month_known) per dated entry.
    Context is the few lines naming the role or degree, right above the date line."""
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    today = _m(now.year, now.month)
    out, last_date = [], -1
    for i, line in enumerate(lines):
        r, s = _RANGE_LINE.match(line), _SINGLE_LINE.match(line)
        if not (r or s):
            continue
        context = " ".join(lines[max(last_date + 1, i - 3):i])
        last_date = i
        if s:
            start = _m(s.group(2), _MONTHS[s.group(1)[:3].lower()])
            out.append((start, start, context, False, int(s.group(2)), True))
            continue
        sm, sy, present, em, ey = r.groups()
        # Year-only dates are read as narrowly as possible: Dec of the start
        # year to Jan of the end year, so "2026 - 2026" counts as one month.
        start = min(today, _m(sy, _MONTHS[sm[:3].lower()] if sm else 12))
        if present:
            end, end_year, month_known = today, now.year, True
        else:
            end = _m(ey, _MONTHS[em[:3].lower()] if em else 1)
            end_year, month_known = int(ey), bool(em)
        out.append((start, max(start, end), context, bool(present), end_year, month_known))
    return out


def experience_months(text, now=None):
    """Months covered by non-internship roles, overlaps merged."""
    now = now or datetime.now()
    spans = sorted((s, e) for s, e, ctx, *_ in _entries(text, now) if not _INTERN.search(ctx))
    total, cur = 0, None
    for s, e in spans:
        if cur and s <= cur[1] + 1:
            cur = (cur[0], max(cur[1], e))
            continue
        if cur:
            total += cur[1] - cur[0] + 1
        cur = (s, e)
    return total + (cur[1] - cur[0] + 1 if cur else 0)


def degrees(text, now=None):
    """[(degree, end_year or None, finished)] for bachelor's-or-higher entries.
    LinkedIn puts a degree's dates on the line right after it. A degree with no
    dates counts as finished: students nearly always show an expected end year,
    while people long out of college often leave the years off."""
    now = now or datetime.now()
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    out = []
    for i, line in enumerate(lines):
        m = _DEGREE.search(line)
        if not m or len(line) > 160 or re.match(r"(activities|grade)\b", line, re.I) \
                or _RANGE_LINE.match(line) or _SINGLE_LINE.match(line):
            continue
        degree = m.group(0).replace(" ", "")
        r = _RANGE_LINE.match(lines[i + 1]) if i + 1 < len(lines) else None
        if not r:
            out.append((degree, None, True))
            continue
        sm, sy, present, em, ey = r.groups()
        if present:
            done = False
        elif em:
            done = _m(ey, _MONTHS[em[:3].lower()]) <= _m(now.year, now.month)
        else:  # year only: assume the academic year ends around June
            done = int(ey) < now.year or (int(ey) == now.year and now.month >= 7)
        out.append((degree, int(ey) if ey else now.year, done))
    # A university entry with no degree name ("Ajou University / Division of
    # Media / 2002 - 2009"): three or more finished years counts as a degree,
    # still-running years count as studying. Short programmes and schools don't.
    for i, line in enumerate(lines):
        r = _RANGE_LINE.match(line)
        context = " ".join(lines[max(0, i - 2):i])
        if not r or _DEGREE.search(context) or _SCHOOL_ONLY.search(context) \
                or not _INSTITUTION.search(context):
            continue
        sm, sy, present, em, ey = r.groups()
        if present or (ey and int(ey) > now.year):
            out.append(("University", int(ey) if ey else now.year, False))
        elif ey and int(ey) - int(sy) >= 3:
            out.append(("University", int(ey), True))
    return out


def _span(months):
    years, rest = divmod(months, 12)
    parts = ([f"{years} yr" + ("s" if years > 1 else "")] if years else []) + \
            ([f"{rest} mo" + ("s" if rest > 1 else "")] if rest or not years else [])
    return " ".join(parts)


def assess(experience_text, education_text, *, min_months=12, now=None):
    """{'ok', 'note', 'exp_months', 'degree'} from the two section texts."""
    now = now or datetime.now()
    months = experience_months(experience_text, now)
    degs = degrees(education_text, now)
    done = [d for d in degs if d[2]]
    degree = (f"{done[0][0]} {done[0][1]}" if done[0][1] else f"{done[0][0]}, no dates") if done else ""
    if not done:
        studying = [d for d in degs if not d[2]]
        note = (f"still studying ({studying[0][0]}, ends {studying[0][1]})" if studying
                else "no finished degree shown on the profile")
    elif months < min_months:
        note = f"only {_span(months)} of experience (internships not counted)"
    else:
        note = ""
    ok = not note
    if ok:
        note = f"{_span(months)} experience · {degree}"
    return {"ok": ok, "note": note, "exp_months": months, "degree": degree}


def student_hint(headline, now=None):
    """Why the headline alone says 'still a student', or ''."""
    now = now or datetime.now()
    m = _STUDENT.search(headline or "")
    if m:
        return f"headline says \"{m.group(0)}\""
    for short, full in _GRAD_YEAR.findall(headline or ""):
        year = int(full) if full else 2000 + int(short)
        if year > now.year or (year == now.year and now.month < 7):
            return f"headline shows graduation in {year}"
    return ""


_SECTIONS_JS = r"""() => {
  const out = {};
  for (const h of document.querySelectorAll('main h2')) {
    const t = h.innerText.trim().toLowerCase();
    if (t !== 'experience' && t !== 'education') continue;
    // The section around this heading, but never a container that also holds
    // another section's heading (or Education dates would count as work).
    let sec = h.closest('section');
    if (!sec || sec.querySelectorAll('h2').length > 1) {
      sec = h;
      while (sec.parentElement && sec.parentElement.querySelectorAll('h2').length === 1) sec = sec.parentElement;
    }
    out[t] = sec.innerText;
  }
  return out;
}"""


_EDUCATION_TOP_JS = r"""() => {
  const h = [...document.querySelectorAll('main h2')].find(x => x.innerText.trim().toLowerCase() === 'education');
  return h ? h.getBoundingClientRect().top - innerHeight / 3 : null;
}"""


# LinkedIn's page doesn't scroll the window: the content scrolls inside a
# container, so position and "at the bottom" are read from that container.
_SCROLLER_JS = r"""() => {
  let el = document.querySelector('main');
  while (el && el !== document.body && el !== document.documentElement) {
    if (/(auto|scroll|overlay)/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight + 10) break;
    el = el.parentElement;
  }
  if (!el || el === document.body || el === document.documentElement) el = document.scrollingElement;
  return el.scrollTop;
}"""


async def read_sections(page, human, max_scrolls=14):
    """Scroll down the open profile the way a reader would until Experience and
    Education have loaded, take their text, then scroll back to the top."""
    found, last, stuck = {}, None, 0
    for _ in range(max_scrolls):
        found = await page.evaluate(_SECTIONS_JS)
        if "experience" in found and "education" in found:
            break
        top = await page.evaluate(_SCROLLER_JS)
        stuck = stuck + 1 if last is not None and abs(top - last) < 5 else 0
        if stuck >= 2:  # scrolling no longer moves: this is the bottom
            break
        last = top
        await human.scroll()
    # LinkedIn draws a section's heading before its entries: bring Education into
    # view and re-read until the text stops changing.
    top = await page.evaluate(_EDUCATION_TOP_JS)
    while top is not None and abs(top) > 120:
        step = max(-700, min(700, top * random.uniform(0.6, 0.9)))
        await page.mouse.wheel(0, step)
        await human.pause(0.15, 0.4)
        new_top = await page.evaluate(_EDUCATION_TOP_JS)
        if new_top is None or abs(new_top - top) < 5:
            break
        top = new_top
    for _ in range(4):
        await human.pause(0.8, 1.6)
        again = await page.evaluate(_SECTIONS_JS)
        if again == found:
            break
        found = again
    await human.pause(1.0, 2.5)
    for _ in range(25):
        if await page.evaluate(_SCROLLER_JS) <= 0:
            break
        await page.mouse.wheel(0, -random.uniform(350, 700))
        await human.pause(0.05, 0.25)
    return found.get("experience", ""), found.get("education", "")
