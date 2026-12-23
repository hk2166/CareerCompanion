"""Feed ingestion and draft creation with synthetic jobs and no external calls."""

from unittest.mock import Mock

from fastapi.testclient import TestClient

from app import config, drafter, enrich, gmail_client, main, pipeline, store
from scraper.sources.newsletters import _parse_feed


def test_batch_ingest_selects_newest_actual_posting(monkeypatch):
    def job(uid, date, title):
        return {"uid": f"fixture:{uid}", "source": "fixture", "company": "Example",
                "location": "Remote", "title": title, "description": "Build software.",
                "url": "https://example.test/" + uid, "posted_at": date}

    newest = job("1", "2026-12-01", "Software Engineer Intern")
    older = job("2", "2026-01-01", "Data Analyst Intern")
    undated = job("3", "n/a", "Robotics Intern")
    newsletter = _parse_feed("""<rss><channel><item>
        <title>We're hiring software engineer interns</title>
        <description>We are hiring software engineer interns</description>
        <link>https://example.test/announcement</link>
        </item></channel></rss>""")
    monkeypatch.setattr(config, "LOCATION_MODE", "all")
    monkeypatch.setattr(pipeline, "fetch_all", Mock(return_value=[
        newest, newest, older, undated, *newsletter]))
    monkeypatch.setattr(enrich, "find_domain", Mock(return_value=("example.test", "fixture")))
    monkeypatch.setattr(enrich, "find_contacts", Mock(return_value=[
        {"full_name": "Taylor", "email": "user@example.test", "persona": "hr"}]))
    create = Mock(return_value=("Subject", "Body", "fake", ""))
    monkeypatch.setattr(drafter, "draft_email", create)
    insert = Mock(wraps=store.insert_jobs)
    monkeypatch.setattr(store, "insert_jobs", insert)
    send = Mock(side_effect=AssertionError("pipeline must stop at review"))
    monkeypatch.setattr(gmail_client, "send_email", send)
    result = pipeline.run_pipeline(log=lambda _: None)
    assert result["companies_new"] == 1 and result["drafts_created"] == 1
    assert insert.call_count == 1 and len(insert.call_args.args[0]) == 4
    assert create.call_args.kwargs["job"]["title"] == newest["title"]
    assert store.draft_queue()[0]["status"] == "pending_review"
    assert store.latest_job_for_company(1)["uid"] == newest["uid"]
    assert store.all_jobs()[0]["uid"] == newest["uid"]
    assert len(store.manual_jobs()) == 1
    assert "https://example.test/announcement" in TestClient(main.app).get("/").text
    assert pipeline.run_pipeline(log=lambda _: None)["drafts_created"] == 0
    assert len(store.all_jobs()) == 4
    send.assert_not_called()


def test_pipeline_counts_validation_in_worker_thread(monkeypatch):
    from app import mailcheck

    store.upsert_company("Example")
    monkeypatch.setattr(pipeline, "fetch_all", lambda *a, **kw: [])
    monkeypatch.setattr(config, "ENRICH_API_KEY", "fake")
    monkeypatch.setattr(enrich, "find_domain", lambda *a: ("example.test", "test"))
    monkeypatch.setattr(enrich, "_search_domain", lambda _: [])
    response = Mock(status_code=200)
    response.json.return_value = {"data": {"result": "valid"}}
    monkeypatch.setattr(mailcheck.requests, "post", Mock(return_value=response))
    first = pipeline.run_pipeline(do_draft=False, log=lambda _: None)
    assert first["address_requests"] == 1 and first["ai_calls"] == 0
    assert store.recent_runs(1)[0]["address_requests"] == 1
    assert pipeline.run_pipeline(do_draft=False, log=lambda _: None)["address_requests"] == 0


def test_zero_pipeline_limits_skip_charges_and_leave_companies_new(monkeypatch):
    company = store.upsert_company("Example")
    lookup = Mock(side_effect=AssertionError("no lookup"))
    draft = Mock(side_effect=AssertionError("no drafting"))
    monkeypatch.setattr(pipeline, "fetch_all", Mock(return_value=[]))
    monkeypatch.setattr(enrich, "find_domain", lookup)
    monkeypatch.setattr(store, "contacts_without_drafts", draft)
    for companies, contacts in [(0, 3), (250, 0)]:
        store.save_settings({"company_limit": companies, "max_contacts_per_company": contacts,
                             "max_drafts_per_run": 0})
        pipeline.run_pipeline(log=lambda _: None)
        assert store.get_company(company["id"])["outreach_state"] == "new"
    lookup.assert_not_called()
    draft.assert_not_called()


def test_independent_limits_and_years_filter(monkeypatch):
    posting = {"uid": "example:abc", "source": "fixture", "company": "Example",
               "title": "Software Engineer", "description": "Requires 4 years of experience"}
    fetch = Mock(return_value=[posting])
    companies = Mock(return_value=[])
    contacts = Mock(return_value=[])
    monkeypatch.setattr(pipeline, "fetch_all", fetch)
    monkeypatch.setattr(store, "companies_by_state", companies)
    monkeypatch.setattr(store, "contacts_without_drafts", contacts)
    store.save_settings({"max_years_experience": 0, "company_limit": 300,
                         "max_drafts_per_run": 7, "himalayas_limit": 0})
    assert pipeline.run_pipeline(log=lambda _: None)["jobs_matched"] == 0
    companies.assert_called_once_with("new", limit=300)
    contacts.assert_called_once_with(limit=7)
    assert fetch.call_args.kwargs["source_limits"]["himalayas"] == 0
    store.save_settings({"max_years_experience": 4})
    assert pipeline.run_pipeline(log=lambda _: None)["jobs_matched"] == 1


def test_source_limits_skip_zero_and_forward_positive(monkeypatch):
    from scraper import fetch

    off, on = Mock(return_value=[]), Mock(return_value=[])
    monkeypatch.setattr(fetch, "NO_SLUG_SOURCES", [("themuse", off), ("arbeitnow", on)])
    fetch.fetch_all([], log=lambda _: None, source_limits={"themuse": 0, "arbeitnow": 10})
    off.assert_not_called()
    on.assert_called_once_with(limit=10)


def test_more_than_three_contacts_and_no_calls_at_zero(monkeypatch):
    people = [{"id": str(i), "jobTitle": role} for i, role in
              enumerate(["CTO", "CEO", "Recruiter", "Recruiter", "Recruiter"])]
    search = Mock(return_value=people)
    monkeypatch.setattr(enrich, "_search_domain", search)
    monkeypatch.setattr(enrich, "_reveal_emails",
                        lambda ids: {i: {"email": f"user{i}@example.test"} for i in ids})
    monkeypatch.setattr(enrich, "checked", lambda address, source: (address, source, True))
    store.save_settings({"max_contacts_per_company": 0})
    assert enrich.find_contacts("Example", "example.test") == []
    search.assert_not_called()
    store.save_settings({"max_contacts_per_company": 4})
    people = enrich.find_contacts("Example", "example.test")
    assert [p["persona"] for p in people] == ["hr", "ceo", "cto", "hr"]
