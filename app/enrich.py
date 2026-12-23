"""Company -> domain -> CEO / CTO / HR contacts.

Two providers, used for what each is actually good at:
  * enrich.so lead-finder  -- SEARCHES a domain for people matching a
    persona. This is the only one that can do discovery.
  * Prospeo enrich-person  -- IDENTIFIES an already-named person and returns
    their email. Used as a second tier when enrich.so finds the person but
    can't reveal an address, or reveals one that doesn't exist.
  * guessed careers@/jobs@/... -- last resort when no named person resolves.

Every address is checked before it's kept (app/mailcheck.py): most guessed
role inboxes don't exist, and each bounce costs Gmail sender reputation.

Domain discovery reuses the waterfall shape proven in the personal-use tool:
email-in-posting -> TLD-in-name -> slug guess with content verification.
"""

import re
import socket
import time

import requests

from app import config, mailcheck

BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/120.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

FREE_PROVIDERS = {
    "gmail", "yahoo", "hotmail", "outlook", "icloud", "aol",
    "protonmail", "mail", "inbox", "zoho", "yandex", "gmx", "live", "msn",
}

LEGAL_SUFFIXES = re.compile(
    r"\s*\b(incorporated|inc|limited|ltd|llc|corp|corporation|gmbh|"
    r"s\.a\.|ag|nv|bv|sas|srl|pty)\b\.?\s*", re.IGNORECASE)

TLD_PATTERN = re.compile(
    r"\b([a-z0-9][a-z0-9\-]+)\.(com|io|ai|co|net|app|dev|cloud|tech|gg|xyz)\b",
    re.IGNORECASE)

TLDS = ["com", "io", "ai", "co", "net", "app", "tech", "dev"]
SLUG_PREFIXES = ["get", "try", "use"]

ENRICH_BASE = "https://dev.enrich.so/api/v3"
# Role inboxes tried in order when no named person resolves; the first one
# that takes mail wins. Most companies have only one or two of these.
ROLE_PREFIXES = ["careers", "jobs", "hiring", "recruiting", "talent", "hr",
                 "people", "hello", "team"]


# ── Persona classification ────────────────────────────────────────────────
# Ordered: first match wins, so "Chief Technology Officer" lands on cto
# rather than being swallowed by a looser pattern.
PERSONA_PATTERNS = [
    ("hr", re.compile(
        r"\b(recruiter|recruiting|talent acquisition|talent partner|"
        r"head of (people|talent)|people ops|people operations|"
        r"human resources|hr manager|hr business partner|chief people officer|"
        r"director of (people|talent|hr)|vp of (people|talent|hr))\b",
        re.IGNORECASE)),
    ("cto", re.compile(
        r"\b(cto|chief technology officer|chief technical officer|"
        r"vp of engineering|vp engineering|head of engineering)\b",
        re.IGNORECASE)),
    ("ceo", re.compile(
        r"\b(ceo|chief executive officer|founder|co.?founder|owner|"
        r"managing director|president)\b",
        re.IGNORECASE)),
]

# Never worth an outreach email for a job application.
EXCLUDE_TITLE = re.compile(
    r"\b(intern|assistant to|executive assistant|"
    r"software engineer|backend|frontend|full.?stack|designer)\b",
    re.IGNORECASE)


def classify_persona(title):
    """Returns 'ceo' | 'cto' | 'hr' | None."""
    title = (title or "").strip()
    if not title or EXCLUDE_TITLE.search(title):
        return None
    for persona, pattern in PERSONA_PATTERNS:
        if pattern.search(title):
            return persona
    return None


# ── Domain discovery ──────────────────────────────────────────────────────

def _name_tokens(text):
    return [w.lower() for w in re.findall(r"[a-zA-Z]{3,}", text or "")]


def _names_overlap(a, b):
    return bool(set(_name_tokens(a)) & set(_name_tokens(b)))


def _dns_resolves(domain):
    try:
        socket.gethostbyname(domain)
        return True
    except Exception:
        return False


def _fetch_text(domain):
    try:
        resp = requests.get(f"https://{domain}", headers=BROWSER_HEADERS,
                            timeout=6, stream=True, allow_redirects=True)
        raw = b""
        for chunk in resp.iter_content(chunk_size=2048):
            raw += chunk
            if len(raw) >= 12000:
                break
        return re.sub(r"<[^>]+>", " ", raw.decode("utf-8", errors="ignore")).lower()
    except Exception:
        return ""


def _content_verify(domain, company):
    if not _dns_resolves(domain):
        return False
    tokens = _name_tokens(company)
    if not tokens:
        return False
    if any(t in domain.lower() for t in tokens):
        return bool(_fetch_text(domain))
    return any(t in _fetch_text(domain) for t in tokens)


def find_domain(company, posting_email=""):
    """Returns (domain, method). ('', 'not-found') when nothing verifies."""
    if posting_email:
        m = re.match(r"[^@]+@([\w.\-]+)", posting_email.strip())
        if m:
            domain = m.group(1).lower()
            if domain.split(".")[0] not in FREE_PROVIDERS and _names_overlap(company, domain):
                return domain, "email-in-posting"

    m = TLD_PATTERN.search(company or "")
    if m:
        candidate = f"{m.group(1).lower()}.{m.group(2).lower()}"
        if _content_verify(candidate, company):
            return candidate, "tld-in-name"

    name = LEGAL_SUFFIXES.sub(" ", re.sub(r"[^\w\s\-]", " ", company or ""))
    slug = re.sub(r"[^a-z0-9]", "", name.lower())
    if len(slug) >= 3:
        candidates = [f"{slug}.{tld}" for tld in TLDS]
        candidates += [f"{p}{slug}.{tld}" for p in SLUG_PREFIXES for tld in TLDS[:4]]
        for domain in candidates:
            if _content_verify(domain, company):
                return domain, "slug-guess"

    return "", "not-found"


# ── enrich.so ─────────────────────────────────────────────────────────────

def _enrich_request(method, path, body=None, retries=2):
    if not config.ENRICH_API_KEY:
        raise RuntimeError("ENRICH_API_KEY not set")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "x-api-key": config.ENRICH_API_KEY,
        "Authorization": f"Bearer {config.ENRICH_API_KEY}",
    }
    last = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.request(method, ENRICH_BASE + path,
                                    headers=headers, json=body, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            last = e
            if attempt < retries:
                time.sleep(2 * attempt)
    raise last


def _search_domain(domain, page_size=50):
    resp = _enrich_request("POST", "/lead-finder/search",
                           {"filters": {"domain": [domain]},
                            "page": 1, "pageSize": page_size})
    data = resp.get("data", {})
    return (data.get("results") or []) if isinstance(data, dict) else (data or [])


def _reveal_emails(lead_ids):
    resp = _enrich_request("POST", "/lead-finder/reveal",
                           {"leads": [{"id": i} for i in lead_ids],
                            "fields": ["email"]})
    data = resp.get("data", {})
    job_id = data.get("jobId") or resp.get("jobId")
    if not job_id:
        return {}
    deadline = time.time() + 90
    while time.time() < deadline:
        r = _enrich_request("GET", f"/lead-finder/reveal-jobs/{job_id}")
        d = r.get("data", {})
        status = d.get("status") or r.get("status")
        if status == "completed":
            revealed = d.get("results") or {}
            if isinstance(revealed, dict):
                revealed = revealed.get("revealed", [])
            out = {}
            for item in (revealed or []):
                lid = item.get("id") or item.get("leadId")
                if lid:
                    out[lid] = item
            return out
        if status in ("failed", "error"):
            return {}
        time.sleep(4)
    return {}


# ── Prospeo ───────────────────────────────────────────────────────────────

def prospeo_email(first, last, company, domain):
    """Second email-finder tier for an already-identified person."""
    if not config.PROSPEO_API_KEY or not (first or last):
        return ""
    payload = {}
    if first:
        payload["first_name"] = first
    if last:
        payload["last_name"] = last
    if company:
        payload["company_name"] = company
    if domain:
        payload["company_website"] = domain
    try:
        # only_verified_email: no address rather than an unconfirmed one
        # (and no charge when there isn't a verified one).
        resp = requests.post("https://api.prospeo.io/enrich-person",
                             headers={"X-KEY": config.PROSPEO_API_KEY,
                                      "Content-Type": "application/json"},
                             json={"only_verified_email": True, "data": payload},
                             timeout=20)
        if resp.status_code != 200:
            return ""
        data = resp.json()
        if data.get("error"):
            return ""
        return (data.get("person", {}).get("email", {}).get("email") or "").strip()
    except Exception:
        return ""


# ── Address checks ────────────────────────────────────────────────────────

def checked(email, source):
    """(email, source, verified) when a provider-found address can take mail,
    else None. One that couldn't be checked at all is kept, unverified: the
    send-time check gets another go at it."""
    chk = mailcheck.check(email)
    if mailcheck.problem(chk, guessed=False):
        return None
    return email, source, chk["result"] == "valid"


def find_role_inbox(domain, skip=()):
    """First role inbox at `domain` that takes mail: (email, check), or
    (None, reason) when none does. If the check can't run at all, the first
    guess is kept and the send-time check catches it later."""
    tried = 0
    for prefix in ROLE_PREFIXES:
        email = f"{prefix}@{domain}"
        if email in skip:
            continue
        chk = mailcheck.check(email)
        if chk["result"] == "unknown" or not mailcheck.problem(chk, guessed=True):
            return email, chk
        tried += 1
        if mailcheck.dead_domain(chk):
            return None, f"{domain} takes no mail ({chk['message']})"
    return None, f"none of the {tried} role inboxes tried at {domain} takes mail"


# ── Public entry point ────────────────────────────────────────────────────

def find_contacts(company_name, domain, *, limit=None):
    """Returns a list of contact dicts ready for the `contacts` table, every
    address checked. Never raises -- a company that can't be enriched, or
    where no address takes mail, returns []."""
    if limit is None:
        from app import store
        limit = store.get_settings()["max_contacts_per_company"]
    if limit <= 0:
        return []
    try:
        people = _search_domain(domain)
    except Exception:
        people = []

    targets = []
    for p in people:
        persona = classify_persona(p.get("jobTitle"))
        if persona:
            targets.append((persona, p))

    # Prefer one of each role. A larger explicit budget can include more people.
    rank = {"hr": 0, "ceo": 1, "cto": 2}
    targets.sort(key=lambda t: rank.get(t[0], 9))
    first, extra = {}, []
    seen = set()
    for persona, person in targets:
        lead_id = person.get("id")
        if lead_id and lead_id in seen:
            continue
        seen.add(lead_id)
        if persona in first:
            extra.append((persona, person))
        else:
            first[persona] = person
    picked = list(first.items())
    if limit > len(rank):
        picked.extend(extra)
    picked = picked[:limit]

    revealed = {}
    lead_ids = [p.get("id") for _, p in picked if p.get("id")]
    if lead_ids:
        try:
            revealed = _reveal_emails(lead_ids)
        except Exception:
            revealed = {}

    out = []
    used = set()
    for persona, p in picked:
        first = p.get("firstName", "") or ""
        last = p.get("lastName", "") or ""
        rev = revealed.get(p.get("id", ""), {})
        raw = rev.get("emailAddress") or rev.get("email") or ""
        email_domain = raw.split("@")[-1].lower() if "@" in raw else ""

        resolved = None
        if raw and email_domain == domain.lower():
            resolved = checked(raw, "enrich")
        if not resolved:
            fallback = prospeo_email(first, last, company_name, domain)
            if fallback:
                resolved = checked(fallback, "prospeo")
        if not resolved:
            continue
        email, source, verified = resolved
        if email.casefold() in used:
            continue
        used.add(email.casefold())

        out.append({
            "full_name": f"{first} {last}".strip(),
            "title": p.get("jobTitle") or "",
            "persona": persona,
            "email": email,
            "email_source": source,
            "verified": verified,
            "linkedin_url": p.get("linkedinUrl") or "",
            "city": p.get("city") or "",
            "country": p.get("countryName") or "",
        })

    # Nothing named resolved -- fall back to a role inbox that takes mail, so
    # the company stays actionable. email_source 'guessed' tells it apart.
    if not out:
        email, chk = find_role_inbox(domain)
        if not email:
            return []
        out.append({
            "full_name": "",
            "title": "",
            "persona": "hr",
            "email": email,
            "email_source": "guessed",
            "verified": chk["result"] == "valid",
            "linkedin_url": "",
            "city": "",
            "country": "",
        })

    return out
