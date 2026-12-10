"""Hosted copy: logins, invite links, the admin page, and that each user sees
and sends only their own drafts, settings, profile files and Gmail."""

import re

import pytest
from fastapi.testclient import TestClient

from app import accounts, config, gmail_client, main, resume, store, tenant

ADMIN = ("admin@example.com", "admin-password-1")


@pytest.fixture
def hosted(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "APP_SECRET_KEY", "test-secret-key-for-accounts")
    monkeypatch.setattr(config, "ADMIN_EMAIL", ADMIN[0])
    monkeypatch.setattr(config, "ADMIN_PASSWORD", ADMIN[1])
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(accounts, "_PBKDF2_ROUNDS", 1000)  # fast tests
    accounts._failures.clear()
    main._run_state.update(running=False, log=[], summary=None, error=None,
                           user_id=None, user_name="")
    # No test may reach Gmail.
    monkeypatch.setattr(gmail_client, "verify_app_password", lambda a, p: None)
    monkeypatch.setattr(gmail_client, "check_connection", lambda: (False, "test"))
    return tmp_path


def _client():
    return TestClient(main.app, base_url="https://testserver")


def _login(client, email, password):
    return client.post("/login", data={"email": email, "password": password},
                       follow_redirects=False)


def _admin_client():
    c = _client()
    r = _login(c, *ADMIN)
    assert r.status_code == 303, r.text
    return c


def _invite_link(client, **form):
    r = client.post("/admin/invites", data=form, follow_redirects=False)
    assert r.status_code == 303
    html = client.get("/admin").text
    return re.findall(r'value="https://testserver(/invite/[^"]+)"', html)[-1]


def _join(link, email="pat@example.com", **over):
    c = _client()
    data = {"name": "Pat Doe", "email": email, "password": "pat-password-1",
            "confirm_password": "pat-password-1", "sender_email": "pat@gmail.com",
            "app_password": "abcd efgh ijkl mnop", "consent": "on", **over}
    return c, c.post(link, data=data, follow_redirects=False)


def _new_user(admin_client, email="pat@example.com"):
    c, r = _join(_invite_link(admin_client), email=email)
    assert r.status_code == 303, r.text
    return c, store.get_user_by_email(email)


# --- Login and access -----------------------------------------------------------

def test_local_copy_has_no_login():
    c = TestClient(main.app)
    assert c.get("/health").status_code == 200
    assert c.get("/login", follow_redirects=False).headers["location"] == "/"
    assert c.get("/admin").status_code == 404


def test_pages_need_login(hosted):
    c = _client()
    r = c.get("/", headers={"accept": "text/html"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert c.get("/run/status").status_code == 401
    assert c.post("/send-approved", follow_redirects=False).headers["location"] == "/login"
    assert c.get("/health").status_code == 200


def test_first_admin_is_user_1(hosted):
    c = _admin_client()
    admin = store.get_user_by_email(ADMIN[0])
    assert admin["id"] == tenant.OWNER_ID and admin["role"] == "admin"
    assert c.get("/admin").status_code == 200


def test_wrong_password_and_lockout(hosted):
    c = _client()
    for _ in range(accounts._FAIL_LIMIT):
        assert _login(c, ADMIN[0], "nope-nope-nope").status_code == 400
    r = _login(c, *ADMIN)
    assert r.status_code == 400 and "Too many" in r.text


def test_forged_cookie_is_refused(hosted):
    c = _admin_client()
    cookie = c.cookies.get(accounts.COOKIE_NAME)
    uid, rest = cookie.split(".", 1)
    forged = _client()
    forged.cookies.set(accounts.COOKIE_NAME, "2." + rest)
    assert forged.get("/run/status").status_code == 401
    genuine = _client()
    genuine.cookies.set(accounts.COOKIE_NAME, cookie)
    assert genuine.get("/run/status").status_code == 200


def test_next_cannot_leave_the_site():
    assert main._safe_next("//evil.example") == "/"
    assert main._safe_next("https://evil.example") == "/"
    assert main._safe_next("/\\evil.example") == "/"
    assert main._safe_next("/drafts") == "/drafts"


# --- Invites ------------------------------------------------------------------------

def test_invite_creates_account_with_encrypted_gmail(hosted):
    admin = _admin_client()
    c, user = _new_user(admin)
    assert user["role"] == "user" and user["id"] != tenant.OWNER_ID
    assert user["sender_email"] == "pat@gmail.com"
    assert "abcd" not in user["gmail_app_password_enc"]
    assert accounts.stored_gmail(user["id"]) == ("pat@gmail.com", "abcdefghijklmnop")
    # Logged straight in, and not an admin.
    assert c.get("/run/status").status_code == 200
    assert c.get("/admin").status_code == 403


def test_invite_link_works_once(hosted):
    admin = _admin_client()
    link = _invite_link(admin)
    assert _join(link)[1].status_code == 303
    _, again = _join(link, email="other@example.com")
    assert again.status_code == 410
    assert store.get_user_by_email("other@example.com") is None


def test_invite_locked_to_email(hosted):
    link = _invite_link(_admin_client(), email="only@example.com")
    _, r = _join(link, email="someone-else@example.com")
    assert r.status_code == 303
    assert store.get_user_by_email("only@example.com")
    assert store.get_user_by_email("someone-else@example.com") is None


def test_invite_refuses_bad_gmail_and_missing_consent(hosted, monkeypatch):
    link = _invite_link(_admin_client())
    _, r = _join(link, consent="")
    assert r.status_code == 400 and "Tick the box" in r.text
    _, r = _join(link, app_password="short")
    assert r.status_code == 400 and "16 letters" in r.text
    monkeypatch.setattr(gmail_client, "verify_app_password",
                        lambda a, p: "Gmail didn't accept that")
    _, r = _join(link)
    assert r.status_code == 400 and "Gmail didn" in r.text
    # None of these used up the link.
    monkeypatch.setattr(gmail_client, "verify_app_password", lambda a, p: None)
    assert _join(link)[1].status_code == 303


def test_unknown_and_expired_links(hosted):
    assert _client().get("/invite/not-a-real-token").status_code == 404
    row, token = accounts.create_invite()
    store.update_invite(row["id"], {"expires_at": "2000-01-01T00:00:00+00:00"})
    assert _client().get(f"/invite/{token}").status_code == 410


def test_revoked_link_stops_working(hosted):
    admin = _admin_client()
    link = _invite_link(admin)
    invite = accounts.find_invite(link.rsplit("/", 1)[1])
    admin.post(f"/admin/invites/{invite['id']}/revoke")
    assert _client().get(link).status_code == 404


# --- Admin actions --------------------------------------------------------------------

def test_disabled_user_is_logged_out(hosted):
    admin = _admin_client()
    c, user = _new_user(admin)
    admin.post(f"/admin/users/{user['id']}/disable")
    assert c.get("/run/status").status_code == 401
    assert _login(_client(), "pat@example.com", "pat-password-1").status_code == 400
    admin.post(f"/admin/users/{user['id']}/enable")
    assert _login(_client(), "pat@example.com", "pat-password-1").status_code == 303


def test_admin_cannot_disable_self(hosted):
    assert _admin_client().post("/admin/users/1/disable").status_code == 400


def test_reset_link_sets_new_password_and_logs_out_old_sessions(hosted):
    admin = _admin_client()
    c, user = _new_user(admin)
    admin.post(f"/admin/users/{user['id']}/reset")
    link = re.findall(r'value="https://testserver(/invite/[^"]+)"', admin.get("/admin").text)[-1]
    r = _client().post(link, data={"password": "brand-new-pass", "confirm_password": "brand-new-pass"},
                       follow_redirects=False)
    assert r.status_code == 303
    assert c.get("/run/status").status_code == 401  # old cookie dead
    assert _login(_client(), "pat@example.com", "brand-new-pass").status_code == 303


def test_admin_can_delete_a_users_gmail_password(hosted):
    admin = _admin_client()
    _, user = _new_user(admin)
    admin.post(f"/admin/users/{user['id']}/forget-gmail")
    assert accounts.stored_gmail(user["id"]) is None


# --- Each user's own data ---------------------------------------------------------------

def _draft_for(user_row):
    with tenant.acting_as(user_row):
        co = store.upsert_company("Acme")
        contact = store.insert_contacts([{"company_id": co["id"], "email": "ceo@acme.test",
                                          "full_name": "C", "persona": "ceo"}])
        contact = contact[0] if contact else store.contacts_for_company(co["id"])[0]
        return store.insert_draft({"contact_id": contact["id"], "company_id": co["id"],
                                   "subject": "s", "body": "b"})


def test_drafts_are_private(hosted):
    admin = _admin_client()
    c, pat = _new_user(admin)
    owner = store.get_user(tenant.OWNER_ID)
    owners_draft = _draft_for(owner)

    with tenant.acting_as(pat):
        assert store.get_draft(owners_draft["id"]) is None
        assert store.draft_queue() == []
        assert store.count_drafts_by_status() == {}
        # Contacts are shared: pat can draft to the owner's contact.
        assert [x["email"] for x in store.contacts_without_drafts()] == ["ceo@acme.test"]
        assert store.approve_drafts([owners_draft["id"]]) == 0
    # Through the web too: approving someone else's draft does nothing.
    c.post(f"/drafts/{owners_draft['id']}/approve")
    with tenant.acting_as(owner):
        assert store.get_draft(owners_draft["id"])["status"] == "pending_review"
        assert len(store.draft_queue()) == 1


def test_settings_are_per_user(hosted):
    admin = _admin_client()
    c, pat = _new_user(admin)
    c.post("/settings", data={"sender_name": "Pat", "daily_send_cap": "7"})
    with tenant.acting_as(pat):
        assert store.get_settings()["sender_name"] == "Pat"
    with tenant.acting_as(store.get_user(1)):
        assert store.get_settings()["sender_name"] != "Pat"


def test_resume_saves_to_the_users_own_folder(hosted):
    admin = _admin_client()
    _, pat = _new_user(admin)
    with tenant.acting_as(pat):
        data, source = resume.load()
        assert source == "template"
        resume.save({**data, "name": "Pat Doe"})
        saved = tenant.profile_dir() / "resume_saved.json"
        assert saved.exists() and str(hosted) in str(saved)
        assert resume.load()[0]["name"] == "Pat Doe"
    with tenant.acting_as(store.get_user(1)):
        assert resume.load()[0].get("name") != "Pat Doe"


def test_gmail_login_is_per_user(hosted, monkeypatch):
    monkeypatch.setattr(config, "SENDER_EMAIL", "owner@gmail.com")
    monkeypatch.setattr(config, "GMAIL_APP_PASSWORD", "ownerownerowner1")
    admin = _admin_client()
    _, pat = _new_user(admin)
    with tenant.acting_as(store.get_user(1)):
        assert gmail_client._account() == ("owner@gmail.com", "ownerownerowner1")
    with tenant.acting_as(pat):
        assert gmail_client._account() == ("pat@gmail.com", "abcdefghijklmnop")
        accounts.forget_gmail(pat["id"])
        # Never falls back to the owner's .env login.
        assert gmail_client.method() is None
        assert gmail_client._account() == ("", "")


def test_changed_secret_key_makes_gmail_unreadable(hosted, monkeypatch):
    admin = _admin_client()
    _, pat = _new_user(admin)
    monkeypatch.setattr(config, "APP_SECRET_KEY", "a-different-key")
    assert accounts.stored_gmail(pat["id"]) is None
    assert accounts.gmail_status(store.get_user(pat["id"])) == "unreadable"


def test_users_have_a_daily_run_limit(hosted, monkeypatch):
    monkeypatch.setattr(config, "MAX_RUNS_PER_USER_PER_DAY", 1)
    calls = []
    monkeypatch.setattr(main, "run_pipeline", lambda **kw: calls.append(kw) or {})
    admin = _admin_client()
    c, pat = _new_user(admin)
    with tenant.acting_as(pat):
        store.start_run()
    r = c.post("/run", data={"company_limit": "500"}, follow_redirects=False)
    assert r.headers["location"] == "/?run_limit=1"
    assert calls == []


def test_someone_elses_run_log_is_hidden(hosted):
    admin = _admin_client()
    c, _ = _new_user(admin)
    main._run_state.update(running=True, log=["drafted -> ceo@acme.test"], user_id=1)
    s = c.get("/run/status").json()
    assert s["running"] and s["other"] and s["log"] == []
    assert admin.get("/run/status").json()["log"] == ["drafted -> ceo@acme.test"]
    main._run_state.update(running=False, log=[], user_id=None)


def test_change_password(hosted):
    admin = _admin_client()
    c, _ = _new_user(admin)
    r = c.post("/settings/password", data={"current_password": "pat-password-1",
               "new_password": "pat-password-2", "confirm_password": "pat-password-2"},
               follow_redirects=False)
    assert r.status_code == 303
    assert c.get("/run/status").status_code == 200  # this browser stays in
    assert _login(_client(), "pat@example.com", "pat-password-2").status_code == 303
