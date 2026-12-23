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
