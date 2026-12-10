"""Accounts for a hosted copy: users, login cookies, invite links, and the
Gmail app passwords people give the app.

Off unless APP_SECRET_KEY is set (see enabled()); a local copy has no login
and everything belongs to the owner, user 1 (app/tenant.py).

Passwords are stored as PBKDF2-SHA256 hashes. A Gmail app password has to be
used again for every send, so it can't be hashed: it is encrypted with a key
derived from APP_SECRET_KEY (Fernet), shown to nobody, and only decrypted at
send time. Invite tokens are stored twice: hashed, to look a link up, and
encrypted, so the admin page can show a pending link again.
"""

import base64
import hashlib
import hmac
import re
import secrets
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet, InvalidToken

from app import config, store, tenant

COOKIE_NAME = "cc_session"
SESSION_DAYS = 30
MIN_PASSWORD_LEN = 10
_PBKDF2_ROUNDS = 600_000
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def enabled():
    return bool(config.APP_SECRET_KEY)


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.isoformat()


def _parse(ts):
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def normalize_email(email):
    return (email or "").strip().lower()


def valid_email(email):
    return bool(EMAIL_RE.match(email or ""))


# --- Password hashing -------------------------------------------------------

def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ROUNDS)
    return "pbkdf2_sha256${}${}${}".format(
        _PBKDF2_ROUNDS, base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode())


def check_password(password, stored):
    try:
        algo, rounds, salt, digest = (stored or "").split("$")
        if algo != "pbkdf2_sha256":
            return False
        got = hashlib.pbkdf2_hmac("sha256", (password or "").encode(),
                                  base64.b64decode(salt), int(rounds))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, base64.b64decode(digest))


def password_problem(password, confirm=None):
    if len(password or "") < MIN_PASSWORD_LEN:
        return f"Use a password of at least {MIN_PASSWORD_LEN} characters."
    if confirm is not None and password != confirm:
        return "The two passwords don't match."
    return None


# --- Encryption of stored secrets ---------------------------------------------

def _fernet():
    if not enabled():
        raise RuntimeError("APP_SECRET_KEY is not set")
    key = hashlib.sha256(b"careercompanion-secrets:" + config.APP_SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(text):
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token):
    """The plain text, or None if it can't be read (APP_SECRET_KEY changed)."""
    try:
        return _fernet().decrypt((token or "").encode()).decode()
    except (InvalidToken, ValueError):
        return None


# --- Login cookie ---------------------------------------------------------------

def _sign(payload):
    key = hashlib.sha256(b"careercompanion-session:" + config.APP_SECRET_KEY.encode()).digest()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def _fingerprint(user):
    """Changes when the password changes, so a reset or a password change
    logs out every other browser."""
    return hashlib.sha256((user.get("password_hash") or "").encode()).hexdigest()[:16]


def make_session(user):
    expires = int(time.time()) + SESSION_DAYS * 86400
    payload = f"{user['id']}.{expires}.{_fingerprint(user)}"
    return f"{payload}.{_sign(payload)}"


def user_from_session(cookie):
    """The logged-in user's row, or None for a missing, forged, expired or
    outdated cookie, or a disabled account."""
    if not enabled() or not cookie:
        return None
    try:
        uid, expires, fp, sig = cookie.split(".")
        payload = f"{uid}.{expires}.{fp}"
        if not hmac.compare_digest(sig, _sign(payload)):
            return None
        if int(expires) < time.time():
            return None
        user = store.get_user(int(uid))
    except ValueError:
        return None
    if not user or user.get("disabled"):
        return None
    if not hmac.compare_digest(fp, _fingerprint(user)):
        return None
    return user


# --- Login, with a brake on password guessing ------------------------------------

_FAIL_WINDOW = 15 * 60
_FAIL_LIMIT = 8
_failures = {}
_fail_lock = threading.Lock()


def _recent_failures(key):
    cutoff = time.time() - _FAIL_WINDOW
    with _fail_lock:
        times = [t for t in _failures.get(key, []) if t > cutoff]
        _failures[key] = times
        return len(times)


def _note_failure(key):
    with _fail_lock:
        _failures.setdefault(key, []).append(time.time())


def login(email, password, client_ip=""):
    """(user, None) on success, else (None, message)."""
    email = normalize_email(email)
    key = (client_ip, email)
    if _recent_failures(key) >= _FAIL_LIMIT:
        return None, "Too many wrong passwords. Wait 15 minutes and try again."
    bootstrap_admin()
    user = store.get_user_by_email(email) if email else None
    if not user or not check_password(password, user.get("password_hash")):
        _note_failure(key)
        return None, "That email and password don't match an account."
    if user.get("disabled"):
        return None, "This account has been turned off. Ask the admin."
    store.update_user(user["id"], {"last_login_at": _iso(_now())})
    with _fail_lock:
        _failures.pop(key, None)
    return user, None


def bootstrap_admin():
    """Creates user 1, the admin, from ADMIN_EMAIL and ADMIN_PASSWORD when
    there are no users yet. Returns the new row, or None."""
    if not enabled() or store.count_users():
        return None
    if not (config.ADMIN_EMAIL and config.ADMIN_PASSWORD):
        return None
    if not valid_email(config.ADMIN_EMAIL) or password_problem(config.ADMIN_PASSWORD):
        raise RuntimeError(
            "ADMIN_EMAIL must be an email address and ADMIN_PASSWORD at least "
            f"{MIN_PASSWORD_LEN} characters, to create the first admin.")
    return store.create_user({
        "email": config.ADMIN_EMAIL, "name": "Admin", "role": "admin",
        "password_hash": hash_password(config.ADMIN_PASSWORD),
    }, user_id=tenant.OWNER_ID)


def needs_admin_env():
    """True when nobody can log in yet because ADMIN_* isn't set."""
    return enabled() and not store.count_users() and not (
        config.ADMIN_EMAIL and config.ADMIN_PASSWORD)


# --- Invites and password-reset links ---------------------------------------------

def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_invite(*, email="", note="", created_by=None, kind="invite", user_id=None):
    """A new link. kind 'invite' creates an account; kind 'reset' sets a
    new password for user_id. Returns (row, token)."""
    token = secrets.token_urlsafe(32)
    row = store.create_invite({
        "token_hash": _token_hash(token),
        "token_enc": encrypt(token),
        "email": normalize_email(email) or None,
        "note": (note or "").strip()[:200] or None,
        "kind": kind,
        "user_id": user_id,
        "created_by": created_by,
        "expires_at": _iso(_now() + timedelta(days=config.INVITE_DAYS)),
    })
    return row, token


def invite_token(row):
    """The token of a stored invite, for the admin page; None if unreadable."""
    return decrypt(row.get("token_enc") or "")


def invite_problem(row):
    """Why a link can't be used, or None if it can."""
    if not row:
        return "This link isn't valid. Ask the admin for a new one."
    if row.get("used_at"):
        return "This link has already been used. Log in instead, or ask the admin for a new one."
    expires = _parse(row.get("expires_at"))
    if not expires or expires < _now():
        return "This link has expired. Ask the admin for a new one."
    return None


def find_invite(token):
    if not token or len(token) > 200:
        return None
    return store.get_invite_by_hash(_token_hash(token))


def pending_invites():
    """Unused, unexpired links, newest first, each with its link token."""
    out = []
    for row in store.list_invites():
        if invite_problem(row):
            continue
        out.append({**row, "token": invite_token(row)})
    return sorted(out, key=lambda r: r.get("created_at") or "", reverse=True)


# --- Gmail app passwords ----------------------------------------------------------

def stored_gmail(uid=None):
    """(sender_email, app_password) this user saved in the app, or None.
    Never called on a local copy: there the Gmail login comes from .env."""
    if not enabled():
        return None
    user = store.get_user(tenant.user_id() if uid is None else uid)
    if not user or not user.get("sender_email") or not user.get("gmail_app_password_enc"):
        return None
    password = decrypt(user["gmail_app_password_enc"])
    if not password:
        return None
    return user["sender_email"], password


def gmail_status(user):
    """'connected', 'unreadable' (APP_SECRET_KEY changed) or 'missing'."""
    if not user.get("sender_email") or not user.get("gmail_app_password_enc"):
        return "missing"
    return "connected" if decrypt(user["gmail_app_password_enc"]) else "unreadable"


def save_gmail(uid, sender_email, app_password):
    store.update_user(uid, {
        "sender_email": normalize_email(sender_email),
        "gmail_app_password_enc": encrypt(config.clean_app_password(app_password)),
    })


def forget_gmail(uid):
    store.update_user(uid, {"gmail_app_password_enc": None})


def app_password_problem(raw):
    pw = config.clean_app_password(raw)
    if not re.fullmatch(r"[A-Za-z]{16}", pw):
        return ("A Gmail app password is 16 letters (Google shows it as four "
                "groups of four). Create one at https://myaccount.google.com/apppasswords.")
    return None


# --- Owner's files on a hosted disk ------------------------------------------------

def seed_owner_profile():
    """When CAREER_PROFILE_DIR points at a persistent disk (Render), copy the
    repo's profile/ folder there the first time, so the owner's resume and
    profile survive redeploys instead of resetting to the repo copy."""
    src = config.ROOT / "profile"
    dst = config.PROFILE_DIR
    if dst.resolve() == src.resolve() or not src.is_dir():
        return False
    if dst.exists() and any(dst.iterdir()):
        return False
    shutil.copytree(src, dst, dirs_exist_ok=True)
    return True
