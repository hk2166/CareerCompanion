"""Recurring searches, new public feeds and their dashboard controls."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import main, pipeline, sender, store, store_local
from scraper.sources import career_feeds as feeds


def test_schedule_is_persistent_and_only_one_worker_catches_up(monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setattr(store_local, "_now", lambda: "2026-06-01T01:15:00+00:00")
    assert not store.reserve_search()
    assert client.post("/settings/schedule", data={"hours": 6, "mode": "search"}).is_success
    assert "2026-06-01 07:15 UTC" in client.get("/").text
    assert not store.reserve_search()
    monkeypatch.setattr(store_local, "_now", lambda: "2026-06-03T02:15:00+00:00")
    with ThreadPoolExecutor(4) as pool:
        runs = list(pool.map(lambda _: store.reserve_search(), range(4)))
    assert len([s for s in runs if s]) == 1
    assert store.get_settings()["next_search"] == "2026-06-03T08:15:00+00:00"
    assert client.post("/settings/schedule", data={"hours": 0, "mode": "search"}).is_success
    assert not store.get_settings()["next_search"]
    assert client.post("/settings/schedule", data={"hours": 6, "mode": "send"}).status_code == 400


@pytest.mark.parametrize("mode,enrich,draft", [
    ("search", False, False), ("enrich", True, False), ("draft", True, True)])
def test_search_waits_for_busy_pipeline_and_never_sends(monkeypatch, mode, enrich, draft):
    store.save_settings({"schedule_hours": 6, "next_search": "2020-01-01", "schedule_mode": mode})
    monkeypatch.setattr(main, "_run_state", {"running": True})
    run = Mock(return_value={})
    monkeypatch.setattr(main, "run_pipeline", run)
    send = Mock()
    monkeypatch.setattr(sender, "send_approved_batch", send)
    fake = lambda target, args, daemon: SimpleNamespace(start=lambda: target(*args))
    monkeypatch.setattr(main.threading, "Thread", fake)
    assert not main._start_search(scheduled=True)
    main._run_state["running"] = False
    assert main._start_search(scheduled=True)
    assert not main._start_search(scheduled=True)
    assert run.call_count == 1
    assert run.call_args.kwargs["do_enrich"] is enrich and run.call_args.kwargs["do_draft"] is draft
    send.assert_not_called()


def test_feed_settings_and_locations_reach_pipeline(monkeypatch):
    client = TestClient(main.app)
    patch = {"remotejobs_limit": 0, "remotefirst_limit": 12, "simplify_grads_limit": 8,
             "simplify_internships_limit": 7, "location_mode": "india"}
    assert client.post("/settings", data=patch).is_success
    fetch = Mock(return_value=[{"uid": "test:1", "company": "Example", "title": "Software Engineer",
                                "location": "New York"}])
    monkeypatch.setattr(pipeline, "fetch_all", fetch)
    summary = pipeline.run_pipeline(do_enrich=False, do_draft=False, log=lambda _: None)
    assert not summary["jobs_matched"]
    for name, value in patch.items():
        if name.endswith("_limit"):
            assert fetch.call_args.kwargs["source_limits"][name.removesuffix("_limit")] == value


def _response(data):
    return SimpleNamespace(raise_for_status=lambda: None, json=lambda: data, content=data)


@pytest.mark.parametrize("source", [feeds.internships, feeds.new_grads])
def test_simplify_only_active_visible_recent_jobs(monkeypatch, source):
    job = {"company_name": "Example", "title": "Software Engineer Intern", "active": True,
           "url": "https://example.test/job", "locations": ["Delhi", "Pune"], "date_posted": 1, "id": "one"}
    get = Mock(return_value=_response([None, job, {**job, "id": "second", "date_posted": 2},
                                      {**job, "id": "three", "date_posted": 3, "active": False},
                                      {**job, "id": "four", "date_posted": 4, "is_visible": False}]))
    monkeypatch.setattr(feeds, "safe_get", get)
    assert not source(limit=0)
    get.assert_not_called()
    [recent] = source(limit=1)
    assert recent["location"] == "Delhi, Pune" and recent["uid"].endswith(":second")


def test_rss_dedup_and_malformed_title(monkeypatch):
    xml = b"""<rss><channel><item><title>Data Engineer at Example</title>
      <guid>job-1</guid><link>https://example.test/job</link></item>
      <item><title>No company</title><link>https://example.test/job2</link></item></channel></rss>"""
    monkeypatch.setattr(feeds, "safe_get", Mock(return_value=_response(xml)))
    [job] = feeds.remote_first()
    assert (job["company"], job["title"], job["uid"]) == ("Example", "Data Engineer", "remotefirst:job-1")


def test_remotejobs_pages_and_keeps_original_application_link(monkeypatch):
    row = {"id": "a", "title": "Software Engineer", "company": {"name": "Example"},
           "apply_url": "https://example.test/apply", "description": "<p>Build &amp; test</p>"}
    get = Mock(side_effect=[_response({"data": [row], "pagination": {"has_more": True}}),
                            _response({"data": [row, {**row, "id": "b"}]})])
    monkeypatch.setattr(feeds, "safe_get", get)
    jobs = feeds.remote_jobs(limit=51)
    assert len(jobs) == 2 and jobs[0]["description"] == "Build & test"
    assert jobs[0]["url"] == row["apply_url"]
    assert get.call_args.kwargs["params"] == {"category": "programming", "limit": 1, "offset": 50}
