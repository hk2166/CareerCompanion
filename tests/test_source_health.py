"""Simulated feeds, provider failures and retry budgets. No real requests."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
import requests
from fastapi.testclient import TestClient

from app import apollo, config, enrich, main, pipeline, starter, store, store_local
from scraper import fetch
from scraper.sources import career_feeds, themuse, util


def response(code=200, payload=None, **kwargs):
    result = Mock(status_code=code, headers={}, **kwargs)
    result.json.return_value = payload
    return result


def test_credit_exhaustion_stops_queued_bulk_attempts(monkeypatch):
    monkeypatch.setattr(config, "APOLLO_API_KEY", "fake")
    post = Mock(return_value=response(422, {
        "error_details": {"code": "BILLING.LIMIT.CREDITS_EXHAUSTED"},
        "error": "do not log this"}))
    monkeypatch.setattr(apollo.requests, "post", post)
    client = apollo.Client(100)
    with ThreadPoolExecutor(8) as pool:
        assert not any(pool.map(lambda i: client.enrich("example.test", [str(i)]), range(8)))
    assert client.requested == post.call_count == 1
    assert "credits exhausted" in client.error and "do not log" not in client.error
    assert not client.search("example.test")


def test_distinguish_billing_from_other_rejections():
    assert "credits exhausted" in apollo._failure(response(422, {"error": "Insufficient credits!"}))
    message = apollo._failure(response(422, {"error": "bad ID for secret@example.test"}))
    assert "request rejected" in message and "secret" not in message and "credits" not in message


def test_provider_health_fallback_and_dashboard(monkeypatch):
    store.upsert_company("Example")
    monkeypatch.setattr(config, "APOLLO_API_KEY", "secret-api-key")
    monkeypatch.setattr(config, "HUNTER_API_KEY", "secret-api-key")
    monkeypatch.setattr(enrich, "find_domain", lambda *args: ("example.test", "fixture"))

    def fetch_jobs(*args, source_stats, **kwargs):
        source_stats["fixture"] = {"postings": 0, "retries": 0, "error": "HTTP 404"}
        return []

    monkeypatch.setattr(pipeline, "fetch_all", fetch_jobs)
    post = Mock(side_effect=[
        response(200, {"people": [{"id":"a", "title":"Recruiter"}]}),
        response(422, {"error":"insufficient credits! secret-api-key"})])
    monkeypatch.setattr(requests, "post", post)
    candidate = {"type":"personal", "position":"Recruiter", "first_name":"Jules",
                 "value":"jules@example.test"}
    monkeypatch.setattr(requests, "get", Mock(side_effect=[
        response(200, {"data":{"emails":[candidate]}}), response(200, {"data":{"status":"valid"}})]))
    logs = []
    run = pipeline.run_pipeline(do_draft=False, log=logs.append)
    assert run["provider_stats"]["Apollo"]["requests"] == 2
    assert run["provider_stats"]["Hunter"]["successful"] == 1
    assert run["contact_sources"] == {"hunter": 1}
    assert store.recent_runs(1)[0]["contact_sources"] == {"hunter": 1}
    html = TestClient(main.app).get("/").text
    assert "lead credits exhausted" in html and "50% · 1/2" in html
    assert "HTTP 404" in html and "Hunter · 1" in html and "done · warnings" in html
    assert "secret-api-key" not in str(run) + html + str(logs)


def miss(name):
    company = store.upsert_company(name)
    store.set_company_state(company["id"], "no_contact")
    return company["id"]


def test_retry_reservation_is_bounded_and_excludes_prior_contacts(monkeypatch):
    monkeypatch.setattr(store_local, "_now", lambda: "2026-01-01T01:00:00+00:00")
    eligible = miss("Retry me")
    store.insert_contacts([{"company_id": miss("Already found"), "email":"user@example.test"}])
    store.insert_draft({"company_id":miss("Already drafted"), "contact_id":999})
    assert not store.reserve_contact_retries(10, 1, 24)
    monkeypatch.setattr(store_local, "_now", lambda: "2026-01-02T01:00:00+00:00")
    with ThreadPoolExecutor(4) as pool:
        attempts = list(pool.map(lambda _: store.reserve_contact_retries(10, 1, 24), range(4)))
    assert [r["id"] for result in attempts for r in result] == [eligible]
    monkeypatch.setattr(store_local, "_now", lambda: "2026-01-03T01:00:00+00:00")
    assert not store.reserve_contact_retries(10, 1, 24)
    assert not store.reserve_contact_retries(0, 2, 24)
    assert not store.reserve_contact_retries(5, 0, 24)


def test_new_companies_use_slots_first_and_recovered_contacts_clear_notes(monkeypatch):
    monkeypatch.setattr(store_local, "_now", lambda: "2026-01-01T01:00:00+00:00")
    old = miss("Old")
    monkeypatch.setattr(store_local, "_now", lambda: "2026-01-03T01:00:00+00:00")
    store.upsert_company("Fresh")
    monkeypatch.setattr(pipeline, "fetch_all", lambda *a, **kw: [])
    monkeypatch.setattr(enrich, "find_domain", lambda *args: ("example.test", "fixture"))
    monkeypatch.setattr(enrich, "find_contacts", lambda company,*a,**kw: [
        {"email": company+"@example.test", "full_name":"Example", "email_source":"hunter"}])
    first = pipeline.run_pipeline(company_limit=1, do_draft=False, log=lambda _:None)
    assert first["contact_retries"] == 0 and store.get_company(old)["outreach_state"] == "no_contact"
    second = pipeline.run_pipeline(company_limit=1, do_draft=False, log=lambda _:None)
    assert second["contact_retries"] == 1 and second["contacts_found"] == 1
    assert store.get_company(old)["outreach_state"] == "enriched"
    assert not store.get_company(old)["notes"]
    assert not store.insert_contacts([{"company_id":2, "email":"old@example.test"}], unique_addresses=True)


@pytest.mark.parametrize("error", [requests.ReadTimeout(), requests.ConnectionError(), response(503)])
def test_simplify_transient_read_retried(monkeypatch, error):
    session = Mock()
    session.get.side_effect = [error, response(200, [])]
    monkeypatch.setattr(util, "_session", lambda:session)
    monkeypatch.setattr(util.time, "sleep", lambda _:None)
    with util.request_stats() as stats:
        assert not career_feeds.internships()
    assert stats == {"retries": 1, "error": ""}
    assert session.get.call_args.kwargs["timeout"] == (8, 45)
    assert session.get.call_count == 2


def test_muse_access_error_is_one_request_and_other_feeds_continue(monkeypatch):
    session = Mock()
    session.get.return_value = response(404)
    monkeypatch.setattr(util, "_session", lambda:session)
    monkeypatch.setattr(fetch, "NO_SLUG_SOURCES", [
        ("themuse", themuse.fetch_jobs), ("empty", lambda: []),
        ("healthy", lambda: [{"title":"Engineer"}])])
    stats = {}
    assert fetch.fetch_all([], log=lambda _:None, source_stats=stats) == [{"title":"Engineer"}]
    assert stats["themuse"]["error"] == "HTTP 404" and not stats["empty"]["error"]
    assert session.get.call_count == 1


@pytest.mark.parametrize("source,heading,title", [
    ("pythonjobs","Backend Engineer, Data, Example Labs","Backend Engineer, Data"),
    ("golangprojects","Backend Engineer&#160;@&#160;Example Labs","Backend Engineer"),
    ("fossjobs","[Full-time] Backend Engineer at Example Labs","Backend Engineer"),
])
def test_public_developer_job_feeds(monkeypatch, source, heading, title):
    entry = f"<item><title>{heading}</title><link>https://example.test/jobs/1</link></item>"
    xml = f"<rss><channel>{entry}{entry}<item><title>Untitled</title></item></channel></rss>".encode()
    get = Mock(return_value=response(content=xml))
    monkeypatch.setattr(career_feeds, "safe_get", get)
    assert not career_feeds.developer_jobs(source, limit=0)
    get.assert_not_called()
    [job] = career_feeds.developer_jobs(source)
    assert (job["title"],job["company"]) == (title, "Example Labs")
    assert job["uid"] == source + ":https://example.test/jobs/1"


def test_board_management_and_pause_persist(monkeypatch):
    client = TestClient(main.app)
    verify = Mock(return_value=True)
    monkeypatch.setitem(main.BOARD_VERIFIERS, "ashby", verify)
    assert "Company boards" in client.get("/settings").text
    assert not store.has_ats_companies()
    action = {"platform":"ashby", "slug":"example"}
    assert client.post("/settings/boards", data={**action, "slug":"../invalid"}).status_code == 400
    verify.assert_not_called()
    assert client.post("/settings/boards", data=action).is_success
    assert len(store.get_ats_companies()) == len(starter.load_starter_boards()) + 1
    assert client.post("/settings/boards", data={**action,"action":"pause"}).is_success
    assert ("ashby", "example") not in store.get_ats_companies()
    assert client.post("/settings/boards", data={**action,"action":"enable"}).is_success
    assert ("ashby", "example") in store.get_ats_companies()
    verify.assert_called_once_with("example")
    assert client.post("/settings", data={"ats_limit":0, "pythonjobs_limit":0}).is_success
    mock = Mock(return_value=[])
    monkeypatch.setattr(pipeline, "fetch_all", mock)
    pipeline.run_pipeline(do_enrich=False, do_draft=False, log=lambda _:None)
    assert mock.call_args.args[0] == []
    assert mock.call_args.kwargs["source_limits"]["pythonjobs"] == 0
