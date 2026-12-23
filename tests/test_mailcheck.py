"""Address checks: the enrich.so call, the send/skip policy, the role-inbox
search, enrichment keeping only working addresses, and the send-time gate.
No network: enrich.so and Gmail are faked."""

from types import SimpleNamespace

import pytest
import requests

from app import config, enrich, gmail_client, mailcheck, sender, store


def chk(result, message="", catch_all=False):
    return {"result": result, "message": message or result, "catch_all": catch_all}


# ── check() ───────────────────────────────────────────────────────────────

def _fake_post(monkeypatch, responses):
    calls = []

    def post(url, json, **kw):
        calls.append(json["email"])
        r = responses[min(len(calls), len(responses)) - 1]
        if isinstance(r, Exception):
            raise r
        status, body = r
        return SimpleNamespace(status_code=status, text=str(body), json=lambda: body)

    monkeypatch.setattr(config, "ENRICH_API_KEY", "sk_test")
    monkeypatch.setattr(mailcheck.requests, "post", post)
    monkeypatch.setattr(mailcheck.time, "sleep", lambda s: None)
    return calls


def test_check_reads_the_verdict(monkeypatch):
    _fake_post(monkeypatch, [(200, {"success": True, "data": {
        "email": "careers@x.io", "result": "invalid",
        "message": "Mailbox does not exist", "isCatchAll": False}})])
    assert mailcheck.check("careers@x.io") == chk("invalid", "Mailbox does not exist")


def test_check_without_a_key_is_unknown(monkeypatch):
    monkeypatch.setattr(config, "ENRICH_API_KEY", "")
    assert mailcheck.check("a@b.co")["result"] == "unknown"


def test_check_retries_rate_limits_then_gives_up(monkeypatch):
    calls = _fake_post(monkeypatch, [(429, {"title": "Too Many Requests"})])
    out = mailcheck.check("a@b.co")
    assert out["result"] == "unknown" and "429" in out["message"]
    assert len(calls) == 3


def test_check_does_not_retry_a_bad_key(monkeypatch):
    calls = _fake_post(monkeypatch, [(401, {"title": "Unauthorized"})])
    assert mailcheck.check("a@b.co")["result"] == "unknown"
    assert len(calls) == 1


def test_check_survives_network_errors(monkeypatch):
    _fake_post(monkeypatch, [requests.ConnectionError("down")])
    assert mailcheck.check("a@b.co")["result"] == "unknown"


# ── problem() ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("result, catch_all, guessed, blocked", [
    ("valid", False, True, False),
    ("invalid", False, False, True),          # provider-found, but gone
    ("invalid", False, True, True),
    ("risky", False, False, False),           # provider found this person
    ("risky", False, True, True),             # unconfirmed guess
    ("risky", True, True, False),             # catch-all takes any address
    ("unknown", False, True, False),          # says nothing; caller decides
])
def test_problem_policy(result, catch_all, guessed, blocked):
    assert bool(mailcheck.problem(chk(result, catch_all=catch_all),
                                  guessed=guessed)) == blocked


def test_dead_domain():
    assert mailcheck.dead_domain(chk("invalid", "Invalid domain or no MX records"))
    assert mailcheck.dead_domain(chk("invalid", "Invalid TLD"))
    assert not mailcheck.dead_domain(chk("invalid", "Mailbox does not exist"))


# ── find_role_inbox() ─────────────────────────────────────────────────────

def _verdicts(monkeypatch, verdicts, default=None):
    tried = []

    def fake_check(email):
        tried.append(email)
        return verdicts.get(email.split("@")[0], default or chk("invalid", "Mailbox does not exist"))
    monkeypatch.setattr(mailcheck, "check", fake_check)
    return tried


def test_role_inbox_skips_missing_mailboxes(monkeypatch):
    tried = _verdicts(monkeypatch, {"hiring": chk("valid")})
    assert enrich.find_role_inbox("x.io")[0] == "hiring@x.io"
    assert tried == ["careers@x.io", "jobs@x.io", "hiring@x.io"]


def test_role_inbox_gives_up_on_a_dead_domain(monkeypatch):
    tried = _verdicts(monkeypatch, {}, chk("invalid", "Invalid domain or no MX records"))
    email, reason = enrich.find_role_inbox("x.io")
    assert email is None and "takes no mail" in reason and len(tried) == 1


def test_role_inbox_wont_keep_an_unconfirmed_guess(monkeypatch):
    _verdicts(monkeypatch, {}, chk("risky", "Could not verify mailbox"))
    assert enrich.find_role_inbox("x.io")[0] is None


def test_role_inbox_takes_a_catch_all_domain(monkeypatch):
    _verdicts(monkeypatch, {}, chk("risky", "Catch-all domain detected", catch_all=True))
    assert enrich.find_role_inbox("x.io")[0] == "careers@x.io"


def test_role_inbox_skips_the_address_being_replaced(monkeypatch):
    _verdicts(monkeypatch, {"careers": chk("valid"), "jobs": chk("valid")})
    assert enrich.find_role_inbox("x.io", skip={"careers@x.io"})[0] == "jobs@x.io"


# ── find_contacts() ───────────────────────────────────────────────────────

def _one_person(monkeypatch, revealed_email, prospeo=""):
    monkeypatch.setattr(enrich, "_search_domain", lambda d: [
        {"id": "L1", "firstName": "Jo", "lastName": "Park", "jobTitle": "CTO"}])
    monkeypatch.setattr(enrich, "_reveal_emails",
                        lambda ids: {"L1": {"email": revealed_email}})
    monkeypatch.setattr(enrich, "prospeo_email", lambda *a: prospeo)


def test_dead_revealed_address_falls_back_to_prospeo(monkeypatch):
    _one_person(monkeypatch, "jo@x.io", prospeo="jo.park@x.io")
    monkeypatch.setattr(mailcheck, "check", lambda e: chk(
        "invalid" if e == "jo@x.io" else "valid"))
    [c] = enrich.find_contacts("X", "x.io")
    assert (c["email"], c["email_source"], c["verified"]) == ("jo.park@x.io", "prospeo", True)


def test_unconfirmed_named_address_is_kept_unverified(monkeypatch):
    _one_person(monkeypatch, "jo@x.io")
    monkeypatch.setattr(mailcheck, "check", lambda e: chk("risky", "Could not verify mailbox"))
    [c] = enrich.find_contacts("X", "x.io")
    assert c["email"] == "jo@x.io" and c["verified"] is False


def test_no_working_address_means_no_contact(monkeypatch):
    _one_person(monkeypatch, "jo@x.io")
    monkeypatch.setattr(mailcheck, "check", lambda e: chk("invalid", "Mailbox does not exist"))
    assert enrich.find_contacts("X", "x.io") == []


# ── send-time gate ────────────────────────────────────────────────────────

def _approved_draft(monkeypatch, verdict, source="guessed"):
    draft = {"id": 7, "status": "approved", "job_id": None, "contact_id": 1,
             "company_id": 1, "subject": "Hi", "body": "Hello"}
    contact = {"id": 1, "email": "careers@x.io", "email_source": source}
    updates, sent = [], []
    monkeypatch.setattr(store, "get_draft", lambda _id: dict(draft))
    monkeypatch.setattr(store, "claim_draft_for_send",
                        lambda _id: {**draft, "status": "sending"})
    monkeypatch.setattr(store, "update_draft", lambda _id, patch: updates.append(patch))
    monkeypatch.setattr(store, "delivery_allowed", lambda _: True)
    monkeypatch.setattr(store, "set_company_state", lambda *a, **k: None)
    monkeypatch.setattr(sender, "outgoing_problems", lambda d: [])
    monkeypatch.setattr(sender, "_resume_attachment", lambda d: (b"%PDF", "Resume.pdf"))
    monkeypatch.setattr(store, "get_contact", lambda _id: contact)
    monkeypatch.setattr(mailcheck, "check", lambda e: verdict)
    monkeypatch.setattr(gmail_client, "send_email", lambda **kw: sent.append(kw) or "gm1")
    return updates, sent


def test_missing_mailbox_is_not_sent(monkeypatch):
    updates, sent = _approved_draft(monkeypatch, chk("invalid", "Mailbox does not exist"))
    ok, detail = sender.send_draft(7)
    assert not ok and not sent
    assert updates[-1]["status"] == "undeliverable"
    assert "careers@x.io" in updates[-1]["error"]


def test_failed_check_leaves_the_draft_approved(monkeypatch):
    updates, sent = _approved_draft(monkeypatch, chk("unknown", "network error"))
    ok, detail = sender.send_draft(7)
    assert not ok and not sent and "try again" in detail
    assert updates[-1] == {"status": "approved"}


def test_unconfirmed_named_contact_still_sends(monkeypatch):
    updates, sent = _approved_draft(monkeypatch, chk("risky"), source="enrich")
    ok, _ = sender.send_draft(7)
    assert ok and sent[0]["to"] == "careers@x.io"
    assert updates[-1]["status"] == "sent"


def test_unconfirmed_guess_is_not_sent(monkeypatch):
    updates, sent = _approved_draft(monkeypatch, chk("risky", "Could not verify mailbox"))
    ok, _ = sender.send_draft(7)
    assert not ok and not sent and updates[-1]["status"] == "undeliverable"


@pytest.mark.parametrize("payload", [[], None, {"data": ["bad"]}, {"data": None}])
def test_unexpected_validation_shape_is_unknown(monkeypatch, payload):
    _fake_post(monkeypatch, [(200, payload)])
    assert mailcheck.check("person@example.test")["result"] == "unknown"


def test_zero_retries_still_requires_one_address_check(monkeypatch):
    store.save_settings({"max_address_retries": 0})
    calls = _fake_post(monkeypatch, [(503, {})])
    assert mailcheck.check("person@example.test")["result"] == "unknown"
    assert len(calls) == 1
