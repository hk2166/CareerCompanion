"""Local delivery invariants. Every service boundary is fake."""

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import gmail_client, mailcheck, main, sender, store, store_local


def draft(index=1, status="approved", **fields):
    company = store.upsert_company("Example")
    contact, = store.insert_contacts([{"company_id": company["id"],
                                       "email": f"person{index}@example.test"}])
    return store.insert_draft({"subject": "Subject", "body": "Body", "status": status,
                               "company_id": company["id"], "contact_id": contact["id"],
                               **fields})["id"]


@pytest.fixture(autouse=True)
def fake_delivery(monkeypatch):
    store.save_settings({"send_gap_min": 0, "send_gap_max": 0})
    monkeypatch.setattr(sender, "_resume_attachment", lambda d: (b"fixture", "CV.pdf"))
    monkeypatch.setattr(mailcheck, "check", lambda email: {"result": "valid"})
    send = Mock(return_value="message-id")
    monkeypatch.setattr(gmail_client, "send_email", send)
    return send


def test_zero_persists_and_pauses_single_and_batch(fake_delivery):
    client = TestClient(main.app)
    r = client.post("/settings", data={"daily_send_cap": 0})
    assert 'name="daily_send_cap" value="0"' in r.text
    i = draft()
    r = client.post(f"/drafts/{i}/send")
    assert "daily cap reached" in r.text.lower()
    assert sender.send_approved_batch()["skipped_cap"]
    assert not sender.send_draft(i)[0]
    assert store.get_draft(i)["status"] == "approved"
    fake_delivery.assert_not_called()


@pytest.mark.parametrize("batch_first", [False, True])
def test_only_one_send_can_take_last_slot(monkeypatch, fake_delivery, batch_first):
    store.save_settings({"daily_send_cap": 1})
    second, first = draft(1), draft(2)
    started, release = threading.Event(), threading.Event()

    def validate(email):
        started.set()
        assert release.wait(3)
        return {"result": "valid"}

    monkeypatch.setattr(mailcheck, "check", validate)
    with ThreadPoolExecutor(max_workers=1) as pool:
        active = pool.submit(sender.send_approved_batch if batch_first
                             else lambda: sender.send_single(first))
        try:
            assert started.wait(2)
            assert store.get_draft(first)["status"] == "sending"
            assert store.resolve_delivery(first, delivered=False) is None
            assert not sender.send_single(second)[0]
        finally:
            release.set()
        active.result(timeout=3)
    assert store.sent_today_count() == 1
    assert store.get_draft(second)["status"] == "approved"
    assert fake_delivery.call_count == 1


def test_batch_rechecks_cap_between_sends(monkeypatch, fake_delivery):
    draft(1)
    draft(2)
    store.save_settings({"send_gap_min": 1, "send_gap_max": 1})
    monkeypatch.setattr(sender.time, "sleep", lambda _: store.save_settings({"daily_send_cap": 0}))
    result = sender.send_approved_batch()
    assert result["skipped_cap"] and fake_delivery.call_count == 1


def test_validation_exception_releases_slot(monkeypatch, fake_delivery):
    store.save_settings({"daily_send_cap": 1})
    d = draft()
    monkeypatch.setattr(mailcheck, "check", Mock(side_effect=ValueError("invalid response")))
    assert not sender.send_single(d)[0]
    assert store.get_draft(d)["status"] == "approved"
    assert store.claim_draft_for_send(draft(2))
    fake_delivery.assert_not_called()


@pytest.mark.parametrize("delivered,expected", [(True, "sent"), (False, "pending_review")])
def test_lost_response_requires_manual_resolution(fake_delivery, delivered, expected):
    d = draft()
    store.save_settings({"daily_send_cap": 1})
    fake_delivery.side_effect = TimeoutError()
    assert not sender.send_single(d)[0]
    assert store.get_draft(d)["status"] == "uncertain"
    assert not sender.send_single(d)[0]
    assert not sender.send_single(draft(2))[0]
    client = TestClient(main.app)
    result = "sent" if delivered else "absent"
    response = client.post(f"/drafts/{d}/resolve", data={"result": result})
    assert response.status_code == 200
    assert store.get_draft(d)["status"] == expected
    assert store.sent_today_count() == int(delivered)
    assert fake_delivery.call_count == 1


def test_abandoned_claim_is_resolvable():
    d = draft()
    store.claim_draft_for_send(d)
    assert store.resolve_delivery(d, delivered=False)["status"] == "pending_review"
    assert not store.approve_drafts([d])  # warning requires individual review


def test_replaced_recipient_invalidates_old_review():
    d = draft(status="pending_review")
    version = store.review_version(store.draft_queue()[0])
    store.update_contact(1, {"email": "updated@example.test"})
    assert not store.approve_reviewed(d, version, "Subject", "Body")
    assert not store.approve_drafts([d], {d: version})
    assert store.get_draft(d)["status"] == "pending_review"


def test_single_approval_saves_edits_and_rechecks_contact():
    d = draft(status="pending_review")
    client = TestClient(main.app)
    version = re.search(r'name="version" value="([^"]+)"', client.get("/drafts").text)[1]
    response = client.post(f"/drafts/{d}/approve", data={
        "subject": "Edited", "body": "New text", "version": version})
    assert response.status_code == 200
    assert store.get_draft(d)["body"] == "New text"
    assert store.get_draft(d)["status"] == "approved"
    store.update_contact(1, {"email": "changed@example.test"})
    assert store.get_draft(d)["status"] == "pending_review"


def test_bulk_only_approves_clean_unchanged_drafts():
    ids = [draft(i, "pending_review") for i in range(4)]
    client = TestClient(main.app)
    html = client.get("/drafts").text
    fields = {field: re.findall(f'name="{field}" value="([^"]+)"', html)
              for field in ("draft_ids", "versions")}
    store.update_draft(ids[0], {"error": "Review required"})
    store.update_draft(ids[1], {"body": "Revised"})
    store.update_draft(ids[2], {"status": "rejected"})
    response = client.post("/drafts/approve-all", data=fields)
    assert "3 changed or flagged" in response.text
    assert [store.get_draft(i)["status"] for i in ids] == [
        "pending_review", "pending_review", "rejected", "approved"]


def test_concurrent_insert_is_idempotent():
    row = dict(contact_id=1, company_id=1, subject="Example", body="Body")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(store.insert_pending_draft, [row] * 4))
    assert sum(bool(r) for r in results) == 1
    assert len(store.all_drafts()) == 1


def test_local_scan_reaches_contacts_past_first_thousand():
    store.insert_contacts([{"company_id": 1, "email": f"p{i}@example.test"} for i in range(1001)])
    rows = [{"id": i, "contact_id": i, "status": "sent"} for i in range(1, 1001)]
    store_local._save("drafts", {"rows": rows, "next_id": 1001})
    assert [r["id"] for r in store.contacts_without_drafts(limit=1)] == [1001]


def test_review_download_matches_the_outgoing_attachment(fake_delivery):
    d = draft()
    result = TestClient(main.app).get(f"/drafts/{d}/attachment")
    assert result.status_code == 200
    assert result.content == b"fixture"
    assert "attachment" in result.headers["content-disposition"]
    fake_delivery.assert_not_called()


def test_pause_during_address_lookup_stops_before_transport(monkeypatch, fake_delivery):
    d = draft()

    def pause(_):
        store.save_settings({"daily_send_cap": 0})
        return {"result": "valid"}

    monkeypatch.setattr(mailcheck, "check", pause)
    assert not sender.send_single(d)[0]
    assert store.get_draft(d)["status"] == "approved"
    fake_delivery.assert_not_called()


def test_address_cleanup_cannot_delete_delivery_history():
    d = draft()
    store.claim_draft_for_send(d)
    assert store.delete_contact(1) is False
    assert store.get_draft(d)["status"] == "sending"


def test_limit_form_legacy_defaults_high_values_and_profile_independence(monkeypatch):
    from app import config

    client = TestClient(main.app)
    monkeypatch.setattr(config, "MAX_SENDS_PER_RUN", 15)
    monkeypatch.setattr(config, "MAX_CONTACTS_PER_COMPANY", 2)
    store.save_settings({"sender_name": "Example", "daily_send_cap": 200})
    settings = client.get("/settings").text
    assert 'name="max_sends_per_run" value="15"' in settings
    assert 'name="max_contacts_per_company" value="2"' in settings
    assert 'max="200"' not in settings
    values = {key: 1250 for key in config.limit_defaults()}
    assert client.post("/settings", data=values).status_code == 200
    assert store.get_settings()["sender_name"] == "Example"
    assert client.post("/settings", data={"sender_name": "New"}).status_code == 200
    assert store.get_settings()["sender_name"] == "New"
    for key in values:
        assert store.get_settings()[key] == 1250
    assert 'name="company_limit" value="1250"' in client.get("/").text
    zeros = {key: 0 for key in values}
    result = client.post("/settings", data=zeros)
    assert result.status_code == 200
    for key in zeros:
        assert store.get_settings()[key] == 0
        assert f'name="{key}" value="0"' in result.text
    assert "CV uploads paused" in result.text
    assert client.post("/settings/upload-cv", files={"cv_file": ("cv.txt", b"foo")}).status_code == 400


@pytest.mark.parametrize("bad", [{"send_gap_min": 100, "send_gap_max": 20},
                                  {"max_sends_per_run": "-1"}, {"company_limit": "2.5"},
                                  {"max_contacts_per_company": ""}])
def test_invalid_limits_do_not_partially_save(bad):
    before = store.get_settings()
    response = TestClient(main.app).post("/settings", data={**bad, "daily_send_cap": 900})
    assert response.status_code == 400
    assert store.get_settings() == before


def test_batch_matches_confirmed_count_even_when_limits_increase(fake_delivery):
    client = TestClient(main.app)
    for i in range(4):
        draft(i)
    store.save_settings({"max_sends_per_run": 2, "daily_send_cap": 500, "drafts_limit": 1})
    page = client.get("/drafts?status_filter=approved").text
    assert 'Send up to 2 of 4 approved' in page
    assert 'name="limit" value="2"' in page
    assert page.count("Send this one now") == 1
    store.save_settings({"max_sends_per_run": 400})
    summary = sender.send_approved_batch(limit=2)
    assert summary["remaining"] == 2 and fake_delivery.call_count == 2
    assert "count confirmed" in summary["detail"]


def test_simulated_large_batch_has_no_hidden_env_ceiling(monkeypatch):
    from app import config

    monkeypatch.setattr(config, "MAX_SENDS_PER_RUN", 15)
    monkeypatch.setattr(store, "used_today_count", lambda: 55)
    monkeypatch.setattr(store, "sent_today_count", lambda: 55 + transport.call_count)
    monkeypatch.setattr(store, "count_drafts_by_status", lambda: {"approved": 110 - transport.call_count})
    monkeypatch.setattr(store, "draft_queue", lambda status, limit: [{"draft_id": n} for n in range(limit)])
    transport = Mock(return_value=(True, "fake"))
    monkeypatch.setattr(sender, "send_draft", transport)
    wait = Mock()
    monkeypatch.setattr(sender.time, "sleep", wait)
    store.save_settings({"daily_send_cap": 200})
    assert "batch size" in sender.send_approved_batch()["detail"]
    assert transport.call_count == 15
    transport.reset_mock()
    store.save_settings({"max_sends_per_run": 110})
    result = sender.send_approved_batch()
    assert result["sent"] == 110 and result["remaining"] == 0
    wait.assert_not_called()


def test_batch_zero_and_daily_budget_are_different(fake_delivery):
    first = draft()
    draft(2)
    draft(3)
    store.save_settings({"max_sends_per_run": 0, "daily_send_cap": 2})
    result = sender.send_approved_batch()
    assert result["skipped_cap"] and "Batch sending paused" in result["detail"]
    fake_delivery.assert_not_called()
    assert sender.send_single(first)[0]
    store.save_settings({"max_sends_per_run": 999})
    result = sender.send_approved_batch()
    assert "remaining allowance" in result["detail"]
    assert result["sent"] == 1 and result["remaining"] == 1


def test_batch_pause_during_validation_leaves_draft_approved(fake_delivery, monkeypatch):
    first = draft()

    def pause(_):
        store.save_settings({"max_sends_per_run": 0})
        return {"result": "valid"}

    monkeypatch.setattr(mailcheck, "check", pause)
    result = sender.send_approved_batch()
    assert result["skipped_cap"] and store.get_draft(first)["status"] == "approved"
    fake_delivery.assert_not_called()


def test_fixed_gap_and_live_progress(monkeypatch, fake_delivery):
    draft()
    draft(2)
    store.save_settings({"send_gap_min": 3, "send_gap_max": 3})
    sleeper = Mock()
    monkeypatch.setattr(sender.time, "sleep", sleeper)
    monkeypatch.setattr(main, "_send_state", {"running": True, "log": [], "summary": None})
    main._background_send(main._send_state, 2)
    sleeper.assert_called_once_with(3)
    payload = TestClient(main.app).get("/send-approved/status").json()
    assert payload["progress"] == {"total": 2, "sent": 2, "failed": 0}
    assert payload["counts"] == {"sent": 2}
    assert payload["running"] is False
