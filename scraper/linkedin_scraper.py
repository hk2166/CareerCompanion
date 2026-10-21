"""Read your own LinkedIn connections list into data/linkedin_connections.csv."""

import csv
import re

from scraper import linkedin_browser as lb
from scraper import linkedin_profile as lp

OUT_DIR = lb.DATA_DIR
OUT_CSV = OUT_DIR / "linkedin_connections.csv"
CONNECTIONS_URL = "https://www.linkedin.com/mynetwork/invite-connect/connections/"

SCRAPED = ("name", "headline", "connected", "profile_url")
FIELDS = ["name", "headline", "company_guess", "role_match", "email", "email_source",
          "email_status", "eligible", "eligibility_note", "exp_months", "degree", "checked_at",
          "connected", "profile_url"]
DEFAULT_ROLES = ["co-founder", "cofounder", "founder", "ceo", "cto", "cfo", "coo",
                 "chief", "head of", "building"]
# Plain "building" catches "Building Skills in Web Dev"; founders write
# "Building @Kenko AI" or lead with "Building OZi".
STRICT_ROLES = {"building": r"^\W*building\b|\bbuilding\s*(?:@|at\b)"}

# LinkedIn renames its CSS classes often, so cards are found structurally: from
# each /in/<slug> link, walk up to the largest element holding only that profile.
EXTRACT_JS = r"""
() => {
  const root = document.querySelector('main') || document.body;
  const norm = href => {
    try {
      const u = new URL(href, location.href);
      const m = u.pathname.match(/^\/in\/[^/]+/);
      return m ? u.origin + m[0] + '/' : '';
    } catch { return ''; }
  };
  const profilesIn = el => new Set(
    [...el.querySelectorAll('a[href*="/in/"]')].map(a => norm(a.href)).filter(Boolean));
  const junk = /^(message|connect|follow|following|pending|more|remove connection|status is .*|member.?s (name|occupation))$/i;
  const out = new Map();
  for (const a of root.querySelectorAll('a[href*="/in/"]')) {
    const url = norm(a.href);
    if (!url || out.has(url)) continue;
    let card = a;
    while (card.parentElement && card.parentElement !== root &&
           profilesIn(card.parentElement).size === 1) {
      card = card.parentElement;
    }
    const text = card.innerText;
    const m = text.match(/connected on [^\n]*?\d{4}/i);
    const connected = m ? m[0].trim() : '';
    const raw = (m ? text.replace(m[0], '\n') : text).split('\n').map(s => s.trim());
    const lines = raw.filter((s, i) => s && !junk.test(s) && s !== raw[i - 1]);
    out.set(url, {name: lines[0] || '', headline: lines[1] || '', connected, profile_url: url});
  }
  return [...out.values()];
}
"""


_ROLE = r"(?:co-?founder|founder|ceo|cto|cfo|coo|cmo|managing director|md)"
_ROLES = rf"{_ROLE}(?:\s*(?:&|and)\s*{_ROLE})*"
_END = r"(?=\s+[-–—>]+\s|\s*[|•·,(]|$)"
_COMPANY_PATTERNS = [  # tried in order
    re.compile(rf"(?:@|\bat\b)\s*([^|•·,]+?){_END}", re.I),              # "CTO @ RoboxCraft", "Co-Founder at Restart"
    re.compile(rf"\b{_ROLES}(?:\s*[,:–—-]\s*|\s+of\s+|\s+)([A-Z0-9][^|•·,]*?){_END}", re.I),  # "Co-founder & CEO Kipps.AI"
    re.compile(rf"(?:^|[|•·]\s*)(?!(?:technical|serial|solo|founding|former|ex)\b)"
               rf"([A-Z0-9][\w.&'’ -]*?)\s+{_ROLES}\s*(?=[|•·,]|$)", re.I),   # "iKala Co-Founder"
    re.compile(rf"\b{_ROLES}\s*\|\s*([A-Z0-9][^|•·,]*?){_END}", re.I),    # "Co-Founder | SakanaAI"
    re.compile(rf"^\W*building\s+([^|•·,]+?){_END}", re.I),              # "Building OZi"
]


def guess_company(headline):
    headline = re.sub(r"[​-‍﻿]", "", headline)
    for pattern in _COMPANY_PATTERNS:
        m = pattern.search(headline)
        name = m.group(1).strip() if m else ""
        if name and not name.lower().endswith(("&", " and")) and not re.fullmatch(_ROLES, name, re.I):
            return name
    return ""


def role_match(headline, roles):
    for role in roles:
        pattern = STRICT_ROLES.get(role.lower(), rf"(?<![a-z]){re.escape(role)}(?![a-z])")
        if re.search(pattern, headline, re.I):
            return role
    return ""


def load_rows():
    if not OUT_CSV.exists():
        return []
    with open(OUT_CSV, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_rows(rows):
    OUT_DIR.mkdir(exist_ok=True)
    tmp = OUT_CSV.with_suffix(".csv.tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(OUT_CSV)  # atomic, so the dashboard never reads a half-written file


def score(rows, roles):
    for r in rows:
        r["company_guess"] = guess_company(r["headline"])
        r["role_match"] = role_match(r["headline"], roles)
        if not r.get("checked_at"):  # a profile check beats a guess from the headline
            hint = lp.student_hint(r["headline"])
            r["eligible"], r["eligibility_note"] = ("no", hint) if hint else ("", "")
    return rows


def save(rows, roles):
    """Merge into the CSV rather than replace it, so a partial run never shrinks
    it and emails found earlier survive a re-scrape."""
    merged = {r["profile_url"]: r for r in load_rows()}
    for r in rows:
        merged[r["profile_url"]] = {**merged.get(r["profile_url"], {}),
                                    **{k: r[k] for k in SCRAPED}}
    write_rows(score(list(merged.values()), roles))


def update_rows(updates):
    """updates: {profile_url: {field: value}} applied to rows already in the CSV."""
    rows = load_rows()
    for r in rows:
        r.update(updates.get(r["profile_url"], {}))
    write_rows(rows)


def rescore(roles=DEFAULT_ROLES):
    rows = score(load_rows(), roles)
    write_rows(rows)
    return rows


def _connections(found):
    rows = list(found.values())
    # Cards without a "Connected on" line are suggestions, not connections.
    if any(r["connected"] for r in rows):
        rows = [r for r in rows if r["connected"]]
    return rows


async def scrape(*, roles=DEFAULT_ROLES, limit=None, headless=False, login_only=False,
                 log=print, stop=None):
    """Returns the connections read this run; the CSV holds every run's merged total."""
    async with lb.session(headless=headless, log=log) as (page, human):
        if login_only:
            log(f"Logged in. Session saved in {lb.PROFILE_DIR.name}/.")
            return []

        await human.pause(1.5, 3.5)
        lb.status("Opening your connections")
        await page.goto(CONNECTIONS_URL, wait_until="domcontentloaded", timeout=60000)
        await human.pause(2.5, 4.5)
        log(f"On {page.url}")

        found, idle = {}, 0
        while idle < 5 and not (stop and stop.is_set()):
            before = len(found)
            for item in await page.evaluate(EXTRACT_JS):
                old = found.get(item["profile_url"])
                if not old or (item["headline"] and not old["headline"]):
                    found[item["profile_url"]] = item
            current = _connections(found)
            if limit and len(current) >= limit:
                current = current[:limit]
                break
            if len(found) > before:
                idle = 0
                save(current, roles)
                log(f"  {len(current)} connections read so far")
                lb.status(f"Reading connections: {len(current)} so far")
            else:
                idle += 1
                more = page.get_by_role("button", name=re.compile(r"show more|load more", re.I))
                if await more.count() and await more.first.is_visible():
                    await human.click(more.first)
                    await human.pause(2.0, 4.0)
            await human.scroll()

        if not found:
            OUT_DIR.mkdir(exist_ok=True)
            shot = OUT_DIR / "linkedin_last_page.png"
            await page.screenshot(path=str(shot))
            log(f"Found no profile cards. Screenshot of the page: {shot}")
            return []
        save(current, roles)
        log(f"Done: {len(current)} connections read this run.")
        return current
