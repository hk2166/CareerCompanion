"""Approve all, per track: the button covers exactly the unflagged drafts the
tab shows, and the store only moves drafts still awaiting review."""

import re
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import main, store, store_supabase


def _draft(i, track, error=None):
    return {"draft_id": i, "status": "pending_review", "role_category": track,
            "error": error, "company_name": f"Co{i}", "persona": "hr",
            "verified": True, "subject": "s", "body": "b", "contact_email": "a@b.co"}


def _page(monkeypatch, drafts, **params):
    seen = {}

    def queue(status=None, track=None, limit=200):
        seen.update(status=status, track=track)
        return [d for d in drafts if not track or d["role_category"] == track]
    monkeypatch.setattr(store, "draft_queue", queue)
    monkeypatch.setattr(store, "count_drafts_by_status", lambda: {"pending_review": len(drafts)})
    monkeypatch.setattr(store, "count_drafts_by_track", lambda: {})
    html = TestClient(main.app).get("/drafts", params=params).text
    return html, seen


def _posted_ids(html):
    return [int(x) for x in re.findall(r'name="draft_ids" value="(\d+)"', html)]


def test_button_covers_unflagged_drafts_of_the_track(monkeypatch):
    drafts = [_draft(1, "robotics"), _draft(2, "robotics", "[guard] invented number"),
              _draft(3, "dev")]
    html, seen = _page(monkeypatch, drafts, track="robotics")
    assert seen["track"] == "robotics"
    assert _posted_ids(html) == [1]
    assert "Approve all 1 Robotics / Embedded drafts" in html
    assert "1 flagged left for review" in html


def test_no_button_outside_the_review_tab(monkeypatch):
    html, _ = _page(monkeypatch, [_draft(1, "dev")], status_filter="approved")
    assert "/drafts/approve-all" not in html


def test_route_approves_posted_ids_and_returns_to_the_track(monkeypatch):
    got = []
    monkeypatch.setattr(store, "approve_drafts", lambda ids: got.append(ids) or len(ids))
    r = TestClient(main.app).post("/drafts/approve-all",
                                  data={"draft_ids": ["4", "9"], "track": "dev"},
                                  follow_redirects=False)
    assert got == [[4, 9]]
    assert r.headers["location"] == "/drafts?status_filter=pending_review&track=dev&approved=2"


def test_store_only_moves_drafts_awaiting_review(monkeypatch):
    calls = []

    class Q:
        def __getattr__(self, name):
            return lambda *a, **k: calls.append((name, a)) or self

        def execute(self):
            return SimpleNamespace(data=[{"id": 4}])
    monkeypatch.setattr(store_supabase, "db", lambda: SimpleNamespace(table=lambda t: Q()))
    assert store_supabase.approve_drafts([4, 9]) == 1
    assert ("eq", ("status", "pending_review")) in calls
    assert ("in_", ("id", [4, 9])) in calls
