"""CSV export: one row per contact, a blank-contact row for companies with
nobody found yet, and the route serves it as a download. Store is faked."""

import csv
import io

from fastapi.testclient import TestClient

from app import export, main, store


def _fake_store(monkeypatch):
    monkeypatch.setattr(store, "all_companies", lambda: [
        {"id": 1, "name": "Acme", "domain": "acme.com",
         "outreach_state": "enriched", "first_seen": "2026-10-01T10:00:00"},
        {"id": 2, "name": "Nobody Inc", "domain": "", "outreach_state": "no_contact",
         "first_seen": "2026-10-02T10:00:00"},
    ])
    monkeypatch.setattr(store, "all_contacts", lambda: [
        {"company_id": 1, "full_name": "Jo Park", "title": "CTO", "persona": "cto",
         "email": "jo@acme.com", "verified": True},
    ])
    monkeypatch.setattr(store, "all_jobs", lambda: [
        {"company_id": 1, "title": "ML Intern", "location": "Remote",
         "url": "https://acme.com/jobs/1"},
    ])


def test_rows_cover_every_company(monkeypatch):
    _fake_store(monkeypatch)
    rows = export.build_rows()
    assert [r["Company"] for r in rows] == ["Acme", "Nobody Inc"]
    assert rows[0]["Persona"] == "CTO / Engineering" and rows[0]["Verified?"] == "Yes"
    assert rows[0]["Job Title(s)"] == "ML Intern"
    assert rows[1]["Contact Email"] == ""


def test_unverified_provider_contacts_are_distinct_from_guesses(monkeypatch):
    _fake_store(monkeypatch)
    monkeypatch.setattr(store, "all_contacts", lambda: [
        {"company_id": 1, "email": "jo@acme.com", "email_source": "apollo"},
        {"company_id": 1, "email": "jobs@acme.com", "email_source": "guessed"},
    ])
    assert [(r["Email Source"], r["Verified?"]) for r in export.build_rows()] == [
        ("Apollo", "No"), ("Guessed inbox", "No"), ("", "")]


def test_export_route_downloads_csv(monkeypatch):
    _fake_store(monkeypatch)
    r = TestClient(main.app).get("/export/csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    assert len(list(csv.DictReader(io.StringIO(r.text)))) == 2
