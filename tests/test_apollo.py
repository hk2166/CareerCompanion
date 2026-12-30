"""Apollo integration with synthetic contacts, temporary storage and no network."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest
import requests
from fastapi.testclient import TestClient

from app import apollo, config, drafter, enrich, mailcheck, main, pipeline, store


def response(body, status=200):
    r = Mock(status_code=status)
    r.json.return_value = body
    return r


def person(pid, title="Recruiter", **fields):
    return {"id": pid, "title": title, "first_name": "Jo", "last_name": "Park",
            "email": f"{pid}@example.test", "email_status": "verified", **fields}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(config, "APOLLO_API_KEY", "test-only-secret")
    post = Mock()
    monkeypatch.setattr(apollo.requests, "post", post)
    monkeypatch.setattr(enrich, "_search_domain", Mock(return_value=[]))
    monkeypatch.setattr(mailcheck, "check", Mock(return_value={"result": "valid"}))
    return post


def test_selects_by_role_before_spending_and_uses_matched_identity(api):
    api.side_effect = [
        response({"people": [
            {"id": "ignored", "title": "Executive Assistant to CEO"},
            {"id": "missing", "title": "Recruiter", "has_email": False},
            {"id": "c", "title": "CTO"}, {"id": "b", "title": "CEO"},
            {"id": "a", "title": "Recruiter", "last_name_obfuscated": "P***"},
            {"id": "a", "title": "Recruiter"}, {"id": "d", "title": "Recruiter"},
        ]}),
        response({"matches": [
            person("b", "CEO", name="Sam Doe"), person("c", "CTO", name="Kim Lee"),
            person("a", city="Delhi", country="India", linkedin_url="https://linkedin.com/in/jo"),
        ]}),
    ]
    contacts = enrich.find_contacts("Example", "EXAMPLE.test", limit=3)
    search, bulk = api.call_args_list
    assert search.args[0].endswith("/mixed_people/api_search")
    assert search.kwargs["params"]["q_organization_domains_list[]"] == "example.test"
    assert search.kwargs["params"]["contact_email_status[]"] == "verified"
    assert bulk.args[0].endswith("/people/bulk_match")
    assert bulk.kwargs["json"] == {"details": [{"id": i} for i in "abc"]}
    assert bulk.kwargs["params"] == {"reveal_personal_emails": "false",
                                    "reveal_phone_number": "false"}
    for req in (search, bulk):
        assert req.kwargs["headers"]["x-api-key"] == "test-only-secret"
        assert req.kwargs["timeout"] > 0 and not req.kwargs["allow_redirects"]
    assert [c["persona"] for c in contacts] == ["hr", "ceo", "cto"]
    assert contacts[0] == {
        "full_name": "Jo Park", "title": "Recruiter", "persona": "hr",
        "email": "a@example.test", "email_source": "apollo", "verified": True,
        "linkedin_url": "https://linkedin.com/in/jo", "city": "Delhi", "country": "India",
    }
    enrich._search_domain.assert_not_called()


def test_incomplete_matches_fill_only_missing_roles_and_honor_address_checks(api, monkeypatch):
    api.side_effect = [
        response({"people": [person("hr"), person("ceo", "CEO"), person("cto", "CTO")]}),
        response({"matches": [person("hr"), None, person("cto", "CTO")]}),
    ]
    mailcheck.check.side_effect = lambda email: {
        "result": {"hr": "risky", "cto": "invalid"}.get(email.split("@")[0], "valid"),
        "message": "test",
    }
    enrich._search_domain.return_value = [
        {"id": "a", "jobTitle": "Recruiter"}, {"id": "b", "jobTitle": "CEO"},
        {"id": "c", "jobTitle": "CTO", "firstName": "Alex"},
    ]
    reveal = Mock(return_value={"b": {"email": "boss@example.test"}})
    monkeypatch.setattr(enrich, "_reveal_emails", reveal)
    monkeypatch.setattr(enrich, "prospeo_email", lambda *a: "alex@example.test")
    contacts = enrich.find_contacts("Example", "example.test", limit=3)
    reveal.assert_called_once_with(["b", "c"])
    assert [(c["email_source"], c["verified"]) for c in contacts] == [
        ("apollo", False), ("enrich", True), ("prospeo", True)]


def test_discards_mismatches_masked_results_and_duplicates_before_validation(api):
    matches = [
        person("1", email="other@unrelated.test"),
        person("2", organization={"primary_domain": "former.test"}),
        person("3", email_status="unavailable"), person("4", match_confidence="low"),
        person("5", name="Name X***"), person("6", email="a@@example.test"),
        person("7", email="work@example.test"), person("8", email="Work@EXAMPLE.test"),
    ]
    api.side_effect = [
        response({"people": [None, {}, *matches]}),
        response({"matches": [*matches, person("unexpected"), "malformed", None]}),
    ]
    [contact] = enrich.find_contacts("Example", "example.test", limit=9)
    assert contact["email"] == "work@example.test"
    mailcheck.check.assert_called_once_with("work@example.test")


@pytest.mark.parametrize("key,limit,cap", [("", 1, 1), ("fake", 0, 1), ("fake", 1, 0)])
def test_no_apollo_calls_when_disabled(api, monkeypatch, key, limit, cap):
    monkeypatch.setattr(config, "APOLLO_API_KEY", key)
    store.save_settings({"max_apollo_per_run": cap})
    contacts = enrich.find_contacts("Example", "example.test", limit=limit)
    api.assert_not_called()
    if limit:
        assert contacts[0]["email_source"] == "guessed"
    else:
        assert not contacts
        enrich._search_domain.assert_not_called()


@pytest.mark.parametrize("failure", [
    response({"error": "test-only-secret"}, 403), response({}, 429),
    response({"people": None}), requests.Timeout("test-only-secret"),
])
def test_failure_stops_apollo_for_run_and_keeps_fallback(api, failure):
    api.side_effect = [failure]
    client = apollo.Client(10)
    for _ in range(2):
        [contact] = enrich.find_contacts("Example", "example.test", apollo_client=client)
        assert contact["email_source"] == "guessed"
    assert api.call_count == 1
    assert client.error and "test-only-secret" not in client.error


def test_bulk_requests_keep_partial_results_without_retrying_failure(api):
    client = apollo.Client(12)
    api.side_effect = [response({"matches": [person("1")]}), requests.Timeout()]
    contacts = client.enrich("example.test", [str(n) for n in range(20)])
    assert list(contacts) == ["1"]
    assert client.requested == 12 and client.error
    assert [len(c.kwargs["json"]["details"]) for c in api.call_args_list] == [10, 2]


def test_concurrent_company_workers_share_one_limit(api):
    client = apollo.Client(5)
    ready = Barrier(4)

    def post(url, **kwargs):
        if url.endswith("/api_search"):
            ready.wait(timeout=5)
            return response({"people": [person("hr"), person("ceo", "CEO")]})
        return response({"matches": []})

    api.side_effect = post
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda i: enrich.find_contacts(
            "Example", f"example{i}.test", limit=2, apollo_client=client), range(4)))
    assert all(rows[0]["email_source"] == "guessed" for rows in results)
    assert client.searches == 4 and client.requested == 5
    assert sum(len(c.kwargs["json"]["details"]) for c in api.call_args_list
               if c.args[0].endswith("bulk_match")) == 5
    assert client.search("extra.test") == [] and client.searches == 4


def test_pipeline_dashboard_and_review_use_saved_limit_and_track_source(api, monkeypatch):
    store.upsert_company("Example")
    monkeypatch.setattr(pipeline, "fetch_all", lambda *a, **kw: [])
    monkeypatch.setattr(enrich, "find_domain", lambda *a: ("example.test", "fixture"))
    monkeypatch.setattr(drafter, "draft_email", Mock(return_value=("Subject", "Body", "test", "")))
    api.side_effect = [
        response({"people": [person("hr"), person("ceo", "CEO")]}),
        response({"matches": [person("hr")]}),
    ]
    client = TestClient(main.app)
    assert client.post("/settings", data={"max_apollo_per_run": "1"}).is_success
    logs = []
    result = pipeline.run_pipeline(log=logs.append)
    assert result["apollo_people"] == result["apollo_searches"] == 1
    assert store.recent_runs(1)[0]["apollo_people"] == 1
    assert api.call_args.kwargs["json"]["details"] == [{"id": "hr"}]
    assert store.all_contacts()[0]["email_source"] == "apollo"
    assert store.draft_queue()[0]["status"] == "pending_review"
    assert "Apollo" in client.get("/drafts").text
    dashboard = client.get("/").text
    assert "Apollo first" in dashboard and "1 via Apollo" in "".join(logs)
    assert "test-only-secret" not in dashboard + "".join(logs)
    assert pipeline.run_pipeline(log=logs.append)["apollo_people"] == 0
    assert api.call_count == 2
