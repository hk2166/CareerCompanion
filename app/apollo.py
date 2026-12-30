"""Apollo people search and work-email enrichment for one pipeline run."""

import re
from threading import Lock

import requests

from app import providers, usage

BASE = "https://api.apollo.io/api/v1"
TITLES = (
    "recruiter", "recruiting", "talent acquisition", "talent partner",
    "head of people", "people operations", "human resources", "HR manager",
    "CEO", "chief executive officer", "founder", "CTO", "chief technology officer",
    "VP of engineering", "head of engineering",
)


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _contact(person, domain):
    """A domain search can include former employers. Check the current match."""
    email = _text(person.get("email"))
    if not re.fullmatch(r"[^@*\s]+@" + re.escape(domain), email, re.IGNORECASE):
        return None
    org = person.get("organization")
    if isinstance(org, dict):
        current = _text(org.get("primary_domain")).lower().removeprefix("www.")
        if current and current != domain:
            return None
    if person.get("match_confidence") in ("low", "none"):
        return None
    if person.get("email_status") and person["email_status"] != "verified":
        return None
    name = _text(person.get("name")) or " ".join(
        _text(person.get(k)) for k in ("first_name", "last_name")).strip()
    if not name or "*" in name:
        return None
    return {
        "full_name": name, "email": email, "title": _text(person.get("title")),
        "linkedin_url": _text(person.get("linkedin_url")),
        "city": _text(person.get("city")), "country": _text(person.get("country")),
    }


def _failure(response):
    """Map recognised API errors to local text. Never echo server HTML, IDs or secrets."""
    status = response.status_code
    try:
        data = response.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    detail = data.get("error_details")
    code = detail.get("code") if isinstance(detail, dict) else data.get("error_code")
    legacy = _text(data.get("error")).lower()
    if code == "BILLING.LIMIT.CREDITS_EXHAUSTED" or "insufficient credits" in legacy:
        reason = "lead credits exhausted. Check Apollo billing or wait for credits to renew"
    elif status == 422:
        reason = "request rejected. Check Apollo enrichment access and request fields"
    else:
        reason = {401: "check the API key", 403: "check endpoint access",
                  429: "rate limit reached"}.get(status, "request failed")
    return f"HTTP {status} · {reason}"


class Client:
    """Shared by all company workers. Reserve people before each paid request."""

    def __init__(self, max_people):
        self.key = providers.key("apollo") if max_people else ""
        self.max_people = max_people
        self.searches = 0
        self.requested = 0
        self.error = ""
        self._lock = Lock()
        self._bulk_lock = Lock()

    def _post(self, path, field, params, body=None):
        # Never retry a potentially billed request or log headers/response bodies.
        try:
            response = requests.post(
                BASE + path, params=params, json=body, timeout=20, allow_redirects=False,
                headers={"x-api-key": self.key, "Accept": "application/json",
                         "Content-Type": "application/json", "Cache-Control": "no-cache"})
            if response.status_code != 200:
                reason = _failure(response)
            else:
                payload = response.json()
                if (isinstance(payload, dict) and isinstance(payload.get(field), list)
                        and not payload.get("error_code") and not payload.get("error")):
                    usage.provider_result("Apollo")
                    return [row for row in payload[field] if isinstance(row, dict)]
                reason = _failure(response) if isinstance(payload, dict) and payload.get("error") else "unexpected response"
        except (requests.RequestException, ValueError):
            reason = "request or response error"
        usage.provider_result("Apollo", reason)
        with self._lock:
            self.error = self.error or f"{path} ({reason})"
        return []

    def search(self, domain):
        if not self.key or not domain:
            return []
        with self._lock:
            if self.error or self.requested >= self.max_people:
                return []
            self.searches += 1
        rows = self._post("/mixed_people/api_search", "people", {
            "q_organization_domains_list[]": domain, "person_titles[]": TITLES,
            "contact_email_status[]": "verified", "page": 1, "per_page": 100,
        })
        # Search names are masked. Use only IDs and titles until enrichment.
        return [{"id": _text(p["id"]), "jobTitle": _text(p.get("title"))}
                for p in rows if _text(p.get("id")) and p.get("has_email") is not False]

    def enrich(self, domain, ids):
        """Fetch at most 10 people per request and associate matches by ID."""
        # A rejected balance check must stop queued paid requests immediately.
        # Keep searches parallel and serialize only the paid enrichment step.
        with self._bulk_lock:
            return self._bulk_matches(domain, ids)

    def _bulk_matches(self, domain, ids):
        contacts = {}
        if not self.key or not domain:
            return contacts
        for start in range(0, len(ids), 10):
            with self._lock:
                remaining = self.max_people - self.requested
                if self.error or remaining <= 0:
                    break
                batch = ids[start:start + min(10, remaining)]
                self.requested += len(batch)
            matches = self._post(
                "/people/bulk_match", "matches",
                {"reveal_personal_emails": "false", "reveal_phone_number": "false"},
                {"details": [{"id": pid} for pid in batch]})
            for person in matches:
                pid = _text(person.get("id"))
                if pid in batch:
                    contact = _contact(person, domain)
                    if contact:
                        contacts[pid] = contact
        return contacts
