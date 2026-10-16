"""POST /run: unchecked boxes must turn steps off, and a second click while
a run is starting must not launch another."""

import threading

import httpx

from fastapi.testclient import TestClient

from app import main, store


def _client(monkeypatch, calls, release=None):
    main._run_state.update(running=False, log=[], summary=None, error=None)

    def fake_run(**kwargs):
        calls.append(kwargs)
        if release:
            release.wait(2)
        return {}

    monkeypatch.setattr(main, "run_pipeline", fake_run)
    return TestClient(main.app)


def test_unchecked_boxes_disable_steps(monkeypatch):
    calls = []
    client = _client(monkeypatch, calls)
    client.post("/run", data={"company_limit": "5"}, follow_redirects=False)
    for _ in range(100):
        if calls:
            break
        threading.Event().wait(0.01)
    assert calls[0]["do_enrich"] is False
    assert calls[0]["do_draft"] is False


def test_checked_boxes_enable_steps(monkeypatch):
    calls = []
    client = _client(monkeypatch, calls)
    client.post("/run", data={"company_limit": "5", "do_enrich": "on",
                              "do_draft": "on"}, follow_redirects=False)
    for _ in range(100):
        if calls:
            break
        threading.Event().wait(0.01)
    assert calls[0]["do_enrich"] is True and calls[0]["do_draft"] is True


def test_second_click_is_busy(monkeypatch):
    calls, release = [], threading.Event()
    client = _client(monkeypatch, calls, release)
    client.post("/run", data={}, follow_redirects=False)
    r = client.post("/run", data={}, follow_redirects=False)
    release.set()
    assert r.headers["location"] == "/?busy=1"


def test_unreachable_database_explains_itself(monkeypatch):
    def down():
        raise httpx.ConnectError("nodename nor servname provided")
    monkeypatch.setattr(store, "count_drafts_by_status", down)
    r = TestClient(main.app).get("/", headers={"Accept": "text/html"})
    assert r.status_code == 503
    assert "reach Supabase" in r.text
