"""Provider contracts with fake responses and no real keychain interaction."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import config, enrich, hunter, mailcheck, main, providers, store


def response(payload, status=200):
    return SimpleNamespace(status_code=status, json=lambda: payload)


def test_hunter_without_enrich(monkeypatch):
    monkeypatch.setattr(config, "HUNTER_API_KEY", "hunter-test")
    person = dict(type="personal", first_name="Jules", last_name="Lee",
                  value="jules@example.test", position="Recruiter")
    people = [None, {**person, "value": "jules@example.org"}, {**person, "type": "generic"},
              {**person, "value": "j***@example.test"}, person, {**person, "position": "CTO"}]
    get = Mock(side_effect=[response({"data": {"emails": people}}),
                            response({"data": {"status": "valid"}})])
    monkeypatch.setattr(hunter.requests, "get", get)
    contacts = enrich.find_contacts("Example", "example.test")
    assert len(contacts) == 1
    assert contacts[0]["full_name"] == "Jules Lee" and contacts[0]["verified"]
    assert contacts[0]["email_source"] == "hunter" and contacts[0]["persona"] == "hr"
    search, verify = get.call_args_list
    assert search.args[0].endswith("/domain-search")
    assert search.kwargs["params"]["domain"] == "example.test"
    assert verify.args[0].endswith("/email-verifier")
    assert verify.kwargs["params"] == {"email": person["value"]}
    for call in (search, verify):
        assert "hunter-test" in call.kwargs["headers"].values()
        assert "hunter-test" not in str(call.kwargs["params"])
        assert not call.kwargs["allow_redirects"]


@pytest.mark.parametrize("name,body,result,catch_all", [
    ("hunter", {"data": {"status": "invalid"}}, "invalid", False),
    ("hunter", {"data": {"status": "accept_all"}}, "risky", True),
    ("hunter", {"data": {"status": "unknown"}}, "unknown", False),
    ("hunter", {"data": {"status": "disposable"}}, "invalid", False),
    ("bouncer", {"status": "deliverable"}, "valid", False),
    ("bouncer", {"status": "undeliverable"}, "invalid", False),
    ("bouncer", {"status": "risky", "domain": {"acceptAll": "yes"}}, "risky", True),
    ("bouncer", {"status": "unknown"}, "unknown", False),
    ("bouncer", {"status": []}, "unknown", False),
])
def test_explicit_verifier_never_falls_back(monkeypatch, name, body, result, catch_all):
    monkeypatch.setattr(config, "ENRICH_API_KEY", "unused")
    monkeypatch.setattr(config, name.upper() + "_API_KEY", "test")
    store.save_settings({"verifier": name, "max_address_retries": 0})
    get = Mock(return_value=response(body))
    monkeypatch.setattr(mailcheck.requests, "get", get)
    monkeypatch.setattr(mailcheck.requests, "post", lambda *a, **kw: pytest.fail("unexpected fallback"))
    check = mailcheck.check("j@example.test")
    assert check["result"] == result and check["catch_all"] == catch_all
    assert get.call_count == 1 and name in get.call_args.args[0]
    assert get.call_args.kwargs["headers"]["x-api-key"] == "test"


def test_keyring_overrides_disable_and_reset(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "HUNTER_API_KEY", "original-test")
    vault = {}
    monkeypatch.setattr(providers.keyring, "set_password", lambda s,k,v: vault.update({k:v}))
    monkeypatch.setattr(providers.keyring, "get_password", lambda s,k: vault.get(k))
    monkeypatch.setattr(providers.keyring, "delete_password", lambda s,k: vault.pop(k))
    client = TestClient(main.app)

    def edit(action, name="hunter", value=""):
        r = client.post("/settings/providers", data={"name":name, "action":action, "api_key":value})
        assert "original-test" not in r.text and "keyring-test" not in r.text
        return r

    assert edit("save", value="keyring-test").is_success
    assert "keyring-test" not in (tmp_path / "db/settings.json").read_text()
    assert providers.key("hunter") == "keyring-test"
    assert edit("verify").is_success and store.get_settings()["verifier"] == "hunter"
    assert edit("disable").is_success and not vault and not providers.key("hunter")
    assert edit("reset").is_success and providers.key("hunter") == "original-test"
    assert edit("save", "other").status_code == 400
    assert edit("verify", "apollo").status_code == 400


def test_locked_keyring_does_not_send_or_fall_back(monkeypatch):
    monkeypatch.setattr(config, "HUNTER_API_KEY", "unused")
    monkeypatch.setattr(providers.keyring, "get_password", Mock(side_effect=RuntimeError("secret")))
    store.save_settings({"key_bouncer":"fake", "verifier":"bouncer"})
    check = mailcheck.check("j@example.test")
    assert check["result"] == "unknown" and "secret" not in check["message"]


def test_no_lookups_on_dashboard_get(monkeypatch):
    monkeypatch.setattr(providers.keyring, "get_password", lambda *a: pytest.fail("keyring on GET"))
    store.save_settings({"key_apollo":"fake"})
    client = TestClient(main.app)
    assert "Apollo first" in client.get("/").text
    assert "Bouncer" in client.get("/settings").text
    for asset in ("workspace.css", "workspace.js", "anime.min.js", "mark.svg"):
        assert client.get("/static/" + asset).is_success


@pytest.mark.parametrize("final_status,expected", [(202, "unknown"), (200, "valid")])
def test_pending_hunter_checks_respect_retry_limit(monkeypatch, final_status, expected):
    monkeypatch.setattr(config, "HUNTER_API_KEY", "test")
    store.save_settings({"max_address_retries": 1})
    monkeypatch.setattr(mailcheck.time, "sleep", lambda _: None)
    get = Mock(side_effect=[response({}, 202), response({"data":{"status":"valid"}}, final_status)])
    monkeypatch.setattr(mailcheck.requests, "get", get)
    assert mailcheck.check("j@example.test")["result"] == expected
    assert get.call_count == 2 and get.call_args_list[0] == get.call_args_list[1]


def test_search_only_does_not_access_provider_credentials(monkeypatch):
    from app import pipeline
    monkeypatch.setattr(providers, "key", lambda *a: pytest.fail("credential during search"))
    monkeypatch.setattr(pipeline, "fetch_all", lambda *a, **kw: [])
    pipeline.run_pipeline(do_enrich=False, do_draft=False, log=lambda _: None)
