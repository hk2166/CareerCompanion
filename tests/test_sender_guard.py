"""The last check before Gmail: a draft with an invented profile link or the
phone number goes back to review instead of being sent."""

from app import drafter, gmail_client, sender, store


def _setup(monkeypatch, body):
    draft = {"id": 7, "status": "approved", "job_id": None, "contact_id": 1,
             "company_id": 1, "subject": "Product Engineer", "body": body}
    updates = []
    monkeypatch.setattr(store, "get_draft", lambda _id: dict(draft))
    monkeypatch.setattr(store, "update_draft_if_status",
                        lambda _id, patch, statuses: updates.append(patch))
    monkeypatch.setattr(drafter, "outgoing_rules", lambda job=None, data=None:
                        (["https://github.com/ashaverma-dev"], "+15555550123"))
    monkeypatch.setattr(store, "claim_draft_for_send", lambda _id: None)

    def no_send(**kw):
        raise AssertionError("must not reach Gmail")
    monkeypatch.setattr(gmail_client, "send_email", no_send)
    return updates


def test_invented_link_goes_back_to_review(monkeypatch):
    updates = _setup(monkeypatch, "My GitHub is github.com/someoneelse.\n\nAsha")
    ok, detail = sender.send_draft(7)
    assert not ok and "someoneelse" in detail
    assert updates[0]["status"] == "pending_review"
    assert updates[0]["error"].startswith("[blocked before send]")


def test_real_link_passes_the_check(monkeypatch):
    updates = _setup(monkeypatch, "My GitHub is github.com/ashaverma-dev.\n\nAsha")
    ok, detail = sender.send_draft(7)
    # Gets past the check to the claim step (stubbed to fail) -- not blocked.
    assert not ok and "blocked" not in detail and updates == []
