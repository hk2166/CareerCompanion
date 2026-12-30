"""Exercise the real delivery path up to a simulated keyring and SMTP server."""

import re
import smtplib
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import config, gmail_client, mailcheck, main, sender, store, store_local

SECRET = "abcdefghijklmnop"


@pytest.fixture
def mail(monkeypatch):
    vault = {}
    monkeypatch.setattr(gmail_client.keyring, "set_password", lambda s, k, p: vault.update({k: p}))
    monkeypatch.setattr(gmail_client.keyring, "get_password", lambda s, k: vault.get(k))
    monkeypatch.setattr(gmail_client.keyring, "delete_password", lambda s, k: vault.pop(k))
    smtp = Mock()
    monkeypatch.setattr(gmail_client.smtplib, "SMTP", Mock(return_value=smtp))
    monkeypatch.setattr(sender, "_resume_attachment", lambda _: (b"test", "test.pdf"))
    monkeypatch.setattr(mailcheck, "check", lambda _: {"result": "valid"})
    store.save_settings({"send_gap_min": 0, "send_gap_max": 0})
    return TestClient(main.app), vault, smtp


def add(client, email, cap=500, **fields):
    response = client.post("/settings/senders", data={
        "email": email, "app_password": SECRET, "enabled": "on", "cap": cap, **fields})
    assert response.status_code == 200 and SECRET not in response.text
    return store.sender_accounts()[-1]["id"]


def draft(n):
    co = store.upsert_company("Example")
    contact, = store.insert_contacts([{"company_id": co["id"], "email": f"job{n}@example.test"}])
    return store.insert_draft({"contact_id": contact["id"], "company_id": co["id"],
                               "subject": "Role", "body": "Hello", "status": "approved"})["id"]


def test_account_lifecycle_without_password_leaks(mail):
    client, vault, smtp = mail
    account_id = add(client, "First@gmail.com", app_password="abcd efgh ijkl mnop")
    smtp.login.assert_called_once_with("first@gmail.com", SECRET)
    assert vault == {account_id: SECRET}
    for url in ["/", "/settings", "/drafts", "/send-approved/status"]:
        assert SECRET not in client.get(url).text
    assert all(SECRET.encode() not in path.read_bytes() for path in store_local.DB_DIR.iterdir())
    assert client.post("/settings/senders", data={"action": "check", "account_id": account_id}).is_success
    assert smtp.login.call_count == 2
    assert client.post("/settings/senders", data={"account_id": account_id, "cap": 5}).is_success
    assert not store.sender_accounts()[0]["enabled"]
    assert client.post("/settings/senders", data={"account_id": account_id, "app_password": SECRET[::-1],
                                                 "enabled": "on", "cap": 3}).is_success
    current = store.sender_accounts()[0]
    assert current["id"] != account_id and vault == {current["id"]: SECRET[::-1]}
    assert client.post("/settings/senders", data={"account_id": current["id"], "action": "remove"}).is_success
    assert not vault and not store.sender_accounts()
    smtp.send_message.assert_not_called()


def test_bad_login_does_not_replace_working_account(mail):
    client, vault, smtp = mail
    aid = add(client, "name@gmail.com")
    smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, SECRET.encode())
    r = client.post("/settings/senders", data={"account_id": aid, "app_password": SECRET[::-1]})
    assert r.status_code == 400 and SECRET not in r.text and SECRET[::-1] not in r.text
    assert vault == {aid: SECRET} and store.sender_accounts()[0]["enabled"]


@pytest.mark.parametrize("email,cap", [("n.ame+test@googlemail.com", 1), ("bad", 1),
                                      ("someone@gmail.com", 501), ("b@work.test", -1)])
def test_invalid_or_duplicate_accounts_never_reach_login(mail, email, cap):
    client, vault, smtp = mail
    add(client, "name@gmail.com")
    r = client.post("/settings/senders", data={"email": email, "cap": cap, "app_password": SECRET})
    assert r.status_code == 400 and smtp.login.call_count == len(vault) == 1


def test_batch_balances_enabled_accounts_and_respects_both_caps(mail, monkeypatch):
    client, vault, smtp = mail
    monkeypatch.setattr(config, "SENDER_EMAIL", "original@gmail.com")
    monkeypatch.setattr(config, "GMAIL_APP_PASSWORD", "originalpassword")
    second = add(client, "second@gmail.com", cap=1)
    add(client, "paused@gmail.com", enabled="")
    ids = [draft(i) for i in range(5)]
    store.save_settings({"daily_send_cap": 4})
    page = client.get("/drafts?status_filter=approved").text
    selected = re.findall(r'name="sender_ids" value="([^"]+)"', page)
    assert len(selected) == 2 and selected[1] == second
    add(client, "later@gmail.com")
    smtp.reset_mock()
    result = sender.send_approved_batch(limit=4, sender_ids=selected)
    assert result["sent"] == 4
    addresses = ["original@gmail.com", "second@gmail.com", "original@gmail.com", "original@gmail.com"]
    assert [call.args[0] for call in smtp.login.call_args_list] == addresses
    assert [str(c.args[0]["From"]) for c in smtp.send_message.call_args_list] == addresses
    assert sorted(store.get_draft(i).get("sender_email") or "" for i in ids) == ["", *sorted(addresses)]
    assert [a["used"] for a in store.sender_accounts()] == [3, 1, 0, 0]
    assert not sender.send_single(next(i for i in ids if store.get_draft(i)["status"] == "approved"))[0]
    assert "From second@gmail.com" in client.get("/drafts?status_filter=sent").text


def test_single_selected_sender_reserves_last_slot_and_rechecks_pause(mail, monkeypatch):
    client, vault, smtp = mail
    add(client, "first@gmail.com")
    second = add(client, "second@gmail.com", cap=1)
    d1, d2 = draft(1), draft(2)

    def pause(_):
        with pytest.raises(store.DailyCapReached):
            store.claim_draft_for_send(d2, [second])
        client.post("/settings/senders", data={"account_id": second, "cap": 1})
        return {"result": "valid"}

    monkeypatch.setattr(mailcheck, "check", pause)
    assert not sender.send_single(d1, second)[0]
    assert store.get_draft(d1)["status"] == "approved"
    smtp.send_message.assert_not_called()


def test_readd_does_not_reset_quota_and_utc_midnight_does_not_reset_account(mail, monkeypatch):
    client, vault, smtp = mail
    monkeypatch.setattr(store_local, "_now", lambda: "2026-06-02T00:05:00+00:00")
    old = add(client, "first@gmail.com", cap=1)
    store.update_draft(draft(1), {"sender_email": "first@gmail.com", "status": "sent",
                                  "sent_at": "2026-06-01T23:59:00+00:00"})
    client.post("/settings/senders", data={"action": "remove", "account_id": old})
    new = add(client, "f.irst@gmail.com", cap=1)
    assert not store.used_today_count() and not store.sender_accounts()[0]["remaining"]
    d = draft(2)
    assert not sender.send_single(d, new)[0]
    monkeypatch.setattr(store_local, "_now", lambda: "2026-06-03T00:05:00+00:00")
    assert sender.send_single(d, new)[0]
    assert smtp.send_message.call_count == 1


@pytest.mark.parametrize("error", [
    smtplib.SMTPDataError(550, b"5.4.5 Daily limit"),
    smtplib.SMTPRecipientsRefused({"job@example.test": (550, b"Daily sending limit exceeded")}),
])
def test_missing_key_or_provider_rejection_stops_batch_without_switching(mail, error):
    client, vault, smtp = mail
    first = add(client, "one@gmail.com")
    add(client, "two@gmail.com")
    draft(1)
    draft(2)
    vault.pop(first)
    assert "Sender unavailable" in sender.send_approved_batch()["detail"]
    smtp.send_message.assert_not_called()
    vault[first] = SECRET
    smtp.send_message.side_effect = error
    assert sender.DAILY_LIMIT_DETAIL in sender.send_approved_batch()["detail"]
    assert smtp.send_message.call_count == 1
    assert store.count_drafts_by_status() == {"approved": 2}


def test_confirmed_senders_and_count_pass_to_worker(mail, monkeypatch):
    client, _, smtp = mail
    aid = add(client, "one@gmail.com")
    worker = Mock()
    monkeypatch.setattr(main, "_send_state", {"running": False})
    monkeypatch.setattr(main.threading, "Thread", worker)
    # Direct route call avoids intercepting the test client's own threads.
    main.send_approved(limit=2, sender_ids=[aid])
    assert worker.call_args.kwargs["args"][1:] == (2, [aid])
    smtp.send_message.assert_not_called()
