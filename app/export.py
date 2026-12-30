"""Builds the full CSV export: every company found hiring, and every
contact found at each one (HR, founders/CEO, CTO -- see app/enrich.py's
persona classification for exactly who counts).

One row per contact. A company with no contact found yet still gets one row
with the contact fields blank, so nothing silently disappears from the
export -- you can see it was checked, and go find someone yourself.
"""

import csv
import io
from collections import defaultdict
from datetime import datetime

from app import store

PERSONA_LABELS = {
    "hr": "HR / Recruiting", "ceo": "Founder / CEO", "cto": "CTO / Engineering",
}

EMAIL_SOURCES = {
    "apollo": "Apollo", "hunter": "Hunter", "enrich": "enrich.so", "prospeo": "Prospeo", "guessed": "Guessed inbox",
}

CSV_HEADERS = [
    "Company", "Domain", "Outreach State", "Job Title(s)", "Location",
    "Job URL", "Contact Name", "Contact Title", "Persona", "Contact Email",
    "Verified?", "First Seen", "Email Source",
]


def _roles_and_url(jobs_for_company, limit=6):
    seen = []
    for j in jobs_for_company:
        title = (j.get("title") or "").strip()
        if title and title not in seen:
            seen.append(title)
    joined = "; ".join(seen[:limit or None])
    if limit and len(seen) > limit:
        joined += f"; +{len(seen) - limit} more"
    location = jobs_for_company[0].get("location", "") if jobs_for_company else ""
    url = jobs_for_company[0].get("url", "") if jobs_for_company else ""
    return joined, location, url


def build_rows():
    """Returns a list of dicts, one per CSV row, ready for csv.DictWriter."""
    limit = store.get_settings()["csv_roles_limit"]
    companies = store.all_companies()
    contacts = store.all_contacts()
    jobs = store.all_jobs()  # newest first, so a company's first job is its latest

    contacts_by_company = defaultdict(list)
    for c in contacts:
        contacts_by_company[c["company_id"]].append(c)

    jobs_by_company = defaultdict(list)
    for j in jobs:
        jobs_by_company[j["company_id"]].append(j)

    rows = []
    for company in companies:
        roles, location, url = _roles_and_url(jobs_by_company.get(company["id"], []), limit)
        base = {
            "Company": company.get("name", ""),
            "Domain": company.get("domain", ""),
            "Outreach State": (company.get("outreach_state") or "").replace("_", " "),
            "Job Title(s)": roles,
            "Location": location,
            "Job URL": url,
            "First Seen": (company.get("first_seen") or "")[:10],
        }

        company_contacts = contacts_by_company.get(company["id"], [])
        if not company_contacts:
            rows.append({
                **base, "Contact Name": "", "Contact Title": "", "Persona": "",
                "Contact Email": "", "Verified?": "", "Email Source": "",
            })
            continue

        for c in company_contacts:
            source = c.get("email_source") or ""
            rows.append({
                **base,
                "Contact Name": c.get("full_name", ""),
                "Contact Title": c.get("title", ""),
                "Persona": PERSONA_LABELS.get(c.get("persona", ""), c.get("persona", "") or ""),
                "Contact Email": c.get("email", ""),
                "Verified?": "Yes" if c.get("verified") else ("No" if c.get("email") else ""),
                "Email Source": EMAIL_SOURCES.get(source, source),
            })

    return rows


def build_csv():
    """Returns (csv_text, filename)."""
    rows = build_rows()
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_HEADERS)
    writer.writeheader()
    writer.writerows(rows)
    filename = f"outreach_companies_and_contacts_{datetime.now().strftime('%Y-%m-%d')}.csv"
    return buf.getvalue(), filename
