"""Hunter personal work addresses, restricted to the requested company domain."""
import re

import requests

from app import providers, usage


def search(domain):
    key = providers.key("hunter")
    if not key:
        return []
    try:
        response = requests.get(
            "https://api.hunter.io/v2/domain-search",
            params={"domain": domain, "type": "personal", "limit": 10},
            headers={"X-API-KEY": key}, timeout=20, allow_redirects=False)
        if response.status_code != 200:
            usage.provider_result("Hunter", f"HTTP {response.status_code}")
            return []
        body = response.json()
    except (requests.RequestException, ValueError):
        usage.provider_result("Hunter", "Request or response error")
        return []
    data = body.get("data") if isinstance(body, dict) else None
    rows = data.get("emails") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        usage.provider_result("Hunter", "Unexpected response")
        return []
    usage.provider_result("Hunter")
    contacts = []
    for row in rows:
        if not isinstance(row, dict) or row.get("type") != "personal":
            continue
        email, first, last, title, linkedin = [
            row[k].strip() if isinstance(row.get(k), str) else ""
            for k in ("value", "first_name", "last_name", "position", "linkedin")]
        if not re.fullmatch(r"[^@*\s]+@" + re.escape(domain), email, re.I):
            continue
        if not (first or last) or "*" in first + last:
            continue
        contacts.append({"id": email.casefold(), "firstName": first, "lastName": last,
                         "jobTitle": title, "email": email,
                         "linkedinUrl": linkedin if linkedin.startswith("https://") else ""})
    return contacts
