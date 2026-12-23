"""Gmail sending with an App Password (SMTP), method choice, and the daily
limit stopping a batch. No network: SMTP is a fake class."""

import smtplib

import pytest

from app import config, gmail_client, mailcheck, sender, store


def test_app_password_as_google_shows_it():
    assert config.clean_app_password(' "abcd efgh ijkl mnop" ') == "abcdefghijklmnop"


def test_method_none_by_default():
    assert gmail_client.method() is None


def test_method_prefers_oauth(monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", "id")
    monkeypatch.setattr(config, "GOOGLE_CLIENT_SECRET", "sec")
    monkeypatch.setattr(config, "GOOGLE_REFRESH_TOKEN", "tok")
    monkeypatch.setattr(config, "GMAIL_APP_PASSWORD", "abcdefghijklmnop")
    monkeypatch.setattr(config, "SENDER_EMAIL", "me@gmail.com")
    assert gmail_client.method() == "oauth"


def test_method_app_password(monkeypatch):
    monkeypatch.setattr(config, "GMAIL_APP_PASSWORD", "abcdefghijklmnop")
    assert gmail_client.method() is None  # needs SENDER_EMAIL too
    monkeypatch.setattr(config, "SENDER_EMAIL", "me@gmail.com")
    assert gmail_client.method() == "app_password"


def _fake_smtp(monkeypatch, login_exc=None, send_exc=None):
    log = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            log.append(("connect", host, port, timeout))

        def starttls(self, context=None):
            log.append(("starttls",))

        def login(self, user, password):
            log.append(("login", user, password))
            if login_exc:
                raise login_exc

        def send_message(self, msg):
            log.append(("send_message", msg))
            if send_exc:
                raise send_exc

        def quit(self):
            log.append(("quit",))

    monkeypatch.setattr(gmail_client.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(config, "GMAIL_APP_PASSWORD", "abcdefghijklmnop")
    monkeypatch.setattr(config, "SENDER_EMAIL", "me@gmail.com")
    return log


def _send():
    return gmail_client.send_email(
        to="hr@x.io", subject="Hi", body="Hello",
        attachments=[(b"%PDF", "Asha_Verma_Resume.pdf")])


def test_smtp_send(monkeypatch):
    log = _fake_smtp(monkeypatch)
    mid = _send()
    steps = [e[0] for e in log]
    assert steps == ["connect", "starttls", "login", "send_message", "quit"]
    assert log[0][1:] == ("smtp.gmail.com", 587, 30)
    assert log[2] == ("login", "me@gmail.com", "abcdefghijklmnop")
    msg = log[3][1]
    assert mid == msg["Message-ID"] and mid.endswith("@gmail.com>")
    assert [p.get_filename() for p in msg.iter_attachments()] == ["Asha_Verma_Resume.pdf"]


def test_auth_failure_explains_fix(monkeypatch):
    log = _fake_smtp(monkeypatch, login_exc=smtplib.SMTPAuthenticationError(535, b"5.7.8"))
    with pytest.raises(RuntimeError) as e:
        _send()
    text = str(e.value)
    assert "apppasswords" in text and "2-Step Verification" in text
    assert "Workspace admin" in text
    assert ("quit",) in log


def test_daily_limit(monkeypatch):
    _fake_smtp(monkeypatch, send_exc=smtplib.SMTPDataError(
        550, b"5.4.5 Daily user sending limit exceeded"))
    with pytest.raises(gmail_client.DailyLimitReached):
        _send()


def test_other_smtp_error_is_wrapped(monkeypatch):
    _fake_smtp(monkeypatch, send_exc=smtplib.SMTPDataError(554, b"nope"))
    with pytest.raises(RuntimeError, match="Gmail SMTP error"):
        _send()


def test_not_set_up():
    with pytest.raises(RuntimeError, match="run ./setup.sh"):
        _send()


def test_check_connection_app_password(monkeypatch):
    log = _fake_smtp(monkeypatch)
    assert gmail_client.check_connection() == (True, "me@gmail.com (app password)")
    assert [e[0] for e in log] == ["connect", "starttls", "login", "quit"]


def test_check_connection_not_set_up():
    assert gmail_client.check_connection() == (False, "not set up")


def test_batch_stops_on_daily_limit(monkeypatch):
    drafts = {i: {"id": i, "draft_id": i, "status": "approved", "contact_id": i,
                  "company_id": 1, "subject": "s", "body": "b"} for i in (1, 2, 3)}
    updates = []
    calls = []
    sleeps = []

    monkeypatch.setattr(store, "count_drafts_by_status", lambda: {"approved": 3})
    monkeypatch.setattr(sender.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(store, "get_settings", lambda: {"daily_send_cap": 25, "send_gap_min": 1, "send_gap_max": 1})
    monkeypatch.setattr(store, "sent_today_count", lambda: 0)
    monkeypatch.setattr(store, "draft_queue", lambda status=None, limit=None: [
        {"draft_id": i, "contact_email": f"c{i}@x.io"} for i in (1, 2, 3)])
    monkeypatch.setattr(store, "get_draft", lambda i: dict(drafts[i]))
    monkeypatch.setattr(store, "claim_draft_for_send", lambda i: dict(drafts[i]))
    monkeypatch.setattr(store, "update_draft",
                        lambda i, patch: updates.append((i, patch)))
    monkeypatch.setattr(store, "delivery_allowed", lambda _: True)
    monkeypatch.setattr(store, "set_company_state", lambda *a, **k: None)
    monkeypatch.setattr(store, "get_contact",
                        lambda i: {"email": f"c{i}@x.io", "email_source": "found"})
    monkeypatch.setattr(sender, "outgoing_problems", lambda d: [])
    monkeypatch.setattr(sender, "_resume_attachment", lambda d: (b"%PDF", "R.pdf"))
    monkeypatch.setattr(mailcheck, "check",
                        lambda e: {"result": "valid", "message": "", "catch_all": False})

    def send_email(**kw):
        calls.append(kw["to"])
        if len(calls) == 2:
            raise gmail_client.DailyLimitReached("limit")
        return "m1"

    monkeypatch.setattr(gmail_client, "send_email", send_email)
    logs = []
    out = sender.send_approved_batch(log=logs.append)
    assert out["sent"] == 1 and out["failed"] == 0
    assert len(calls) == 2
    assert [u for u in updates if u[0] == 2][-1] == (2, {"status": "approved"})
    assert sender.DAILY_LIMIT_DETAIL in out["detail"]
    assert any(sender.DAILY_LIMIT_DETAIL in m for m in logs)
    assert len(sleeps) == 1  # one gap before the 2nd send, none after


def test_dashboard_only_contacts_gmail_on_request(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    log = _fake_smtp(monkeypatch)
    gmail_client._check_cache.clear()
    client = TestClient(main.app)
    assert "Check Gmail connection" in client.get("/").text
    assert client.get("/gmail/check").status_code == 405
    assert log == []
    assert "Gmail connected as me@gmail.com" in client.post("/gmail/check").text
    assert "Gmail connected as me@gmail.com" in client.get("/").text
    assert all(e[0] != "send_message" for e in log)
    connects = [e for e in log if e[0] == "connect"]
    assert len(connects) == 1 and connects[0][3] == gmail_client.CHECK_TIMEOUT
    _send()  # sending keeps the long timeout
    assert [e for e in log if e[0] == "connect"][-1][3] == 30


def test_batch_stops_when_no_resume_to_attach(monkeypatch):
    drafts = {i: {"id": i, "draft_id": i, "status": "approved", "contact_id": i,
                  "company_id": 1, "subject": "s", "body": "b"} for i in (1, 2, 3)}
    sleeps, attempts = [], []
    monkeypatch.setattr(store, "count_drafts_by_status", lambda: {"approved": 3})
    monkeypatch.setattr(sender.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(store, "get_settings", lambda: {"daily_send_cap": 25, "send_gap_min": 1, "send_gap_max": 1})
    monkeypatch.setattr(store, "sent_today_count", lambda: 0)
    monkeypatch.setattr(store, "draft_queue", lambda status=None, limit=None: [
        {"draft_id": i, "contact_email": f"c{i}@x.io"} for i in (1, 2, 3)])
    monkeypatch.setattr(store, "get_draft", lambda i: dict(drafts[i]))
    monkeypatch.setattr(store, "claim_draft_for_send",
                        lambda i: attempts.append(i) or dict(drafts[i]))
    monkeypatch.setattr(store, "update_draft", lambda i, patch: None)
    monkeypatch.setattr(store, "get_contact", lambda i: {"email": f"c{i}@x.io"})
    monkeypatch.setattr(sender, "outgoing_problems", lambda d: [])
    monkeypatch.setattr(sender, "_resume_attachment", lambda d: None)
    out = sender.send_approved_batch()
    assert attempts == [1] and sleeps == []
    assert out["sent"] == 0 and out["failed"] == 0
    assert "no resume to attach" in out["detail"]
