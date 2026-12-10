"""Who the current request (or background run) acts for.

Every per-person piece of data -- drafts, settings, the profile folder with
the CV and resume, the Gmail login -- belongs to one user. The storage layer
and the profile helpers read the current user from here instead of taking a
user id on every call.

User 1 is the owner: the admin of a hosted copy, and the only user of a
local copy (no APP_SECRET_KEY, no login). The owner's files are the original
profile/ folder (config.PROFILE_DIR), and drafts written before accounts
existed belong to the owner. Everyone else gets DATA_DIR/users/<id>/profile.

A web request sets the user in app/main.py's middleware. A background thread
does not inherit it, so code that starts one sets it inside the thread with
acting_as().
"""

import contextvars
from contextlib import contextmanager

from app import config

OWNER_ID = 1

_user = contextvars.ContextVar("career_user", default=None)


def user():
    """The current user's row, or None when nobody is logged in (a local
    copy, a script, or a public page)."""
    return _user.get()


def user_id():
    u = _user.get()
    return u["id"] if u else OWNER_ID


def is_owner():
    return user_id() == OWNER_ID


def is_admin():
    u = _user.get()
    return u is None or u.get("role") == "admin"


def set_user(row):
    """Sets the current user; returns a token for reset()."""
    return _user.set(row)


def reset(token):
    _user.reset(token)


@contextmanager
def acting_as(row):
    token = _user.set(row)
    try:
        yield
    finally:
        _user.reset(token)


def profile_dir(uid=None):
    """The folder holding this user's profile.json, CV, resume and memory.
    Read at call time so tests that point config.PROFILE_DIR elsewhere work."""
    uid = user_id() if uid is None else uid
    if uid == OWNER_ID:
        return config.PROFILE_DIR
    path = config.DATA_DIR / "users" / str(int(uid)) / "profile"
    path.mkdir(parents=True, exist_ok=True)
    return path
