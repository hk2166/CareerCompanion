"""File-based storage backend: the same public functions as app/store.py,
backed by JSON files under DB_DIR instead of Supabase.

Layout: one `{"next_id": int, "rows": [...]}` file per table, `settings.json`
for the single settings object, and an append-only `jobs.jsonl`. Every public
function runs under an exclusive flock on DB_DIR/.lock and reads from disk, so
several processes (web server, pipeline, scripts) can share one directory."""

import fcntl
import functools
import json
import logging
import os
import tempfile
import threading
from datetime import datetime, timezone

from app import config, tenant

log = logging.getLogger(__name__)

DB_DIR = config.DATA_DIR / "db"

# Every schema column per table (supabase_schema.sql); unsupplied -> None.
_COLUMNS = {
    "companies": ["id", "name", "domain", "domain_method", "outreach_state",
                  "notes", "first_seen", "last_updated"],
    "contacts": ["id", "company_id", "full_name", "title", "persona", "email",
                 "email_source", "verified", "linkedin_url", "city", "country",
                 "created_at"],
    "drafts": ["id", "user_id", "contact_id", "company_id", "job_id", "subject",
               "body", "model", "status", "error", "gmail_message_id",
               "created_at", "reviewed_at", "sent_at"],
    "runs": ["id", "user_id", "started_at", "finished_at", "status",
             "jobs_fetched", "jobs_matched", "companies_new", "contacts_found",
             "drafts_created", "log"],
    "users": ["id", "email", "name", "role", "password_hash", "sender_email",
              "gmail_app_password_enc", "disabled", "created_at", "last_login_at"],
    "invites": ["id", "token_hash", "token_enc", "email", "note", "kind",
                "user_id", "created_by", "created_at", "expires_at", "used_at",
                "used_by"],
    "ats_companies": ["id", "company_name", "platform", "slug", "verified_at"],
    "jobs": ["id", "uid", "company_id", "source", "title", "location", "url",
             "posted_at", "role_category", "seniority_signal", "posting_email",
             "description", "first_seen"],
}

DRAFT_QUEUE_COLUMNS = [
    "draft_id", "subject", "body", "status", "created_at", "error",
    "contact_name", "contact_title", "contact_email", "persona", "verified",
    "linkedin_url", "company_name", "company_domain", "job_title", "job_url",
    "role_category",
]

_SETTINGS_DEFAULTS = {
    "id": 1, "sender_name": "", "sender_headline": "", "resume_summary": "",
    "tone_instructions": "", "daily_send_cap": 15, "auto_draft": True,
}


def _now():
    return datetime.now(timezone.utc).isoformat()


# --- Locking ---------------------------------------------------------------

_tls = threading.local()


def _locked(fn):
    """Hold an exclusive cross-process lock for the whole call. Re-entrant
    within a thread: only the outermost call opens and locks the file."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        depth = getattr(_tls, "depth", 0)
        if depth:
            _tls.depth = depth + 1
            try:
                return fn(*args, **kwargs)
            finally:
                _tls.depth -= 1
        DB_DIR.mkdir(parents=True, exist_ok=True)
        with open(DB_DIR / ".lock", "a+") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            _tls.depth = 1
            try:
                return fn(*args, **kwargs)
            finally:
                _tls.depth = 0
                fcntl.flock(lock_file, fcntl.LOCK_UN)
    return wrapper


# --- File helpers ----------------------------------------------------------

def _corrupt(path, err):
    return RuntimeError(
        f"{path} is not valid JSON ({err}). "
        f"Fix or restore it -- the app won't overwrite it.")


def _atomic_write(path, text):
    DB_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=DB_DIR, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_json(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except ValueError as err:
        raise _corrupt(path, err) from err


def _load(table):
    return _read_json(DB_DIR / f"{table}.json", {"next_id": 1, "rows": []})


def _save(table, data):
    _atomic_write(DB_DIR / f"{table}.json", json.dumps(data))


def _new_row(table, fields, defaults, data):
    """Build a full row (every schema column) and assign the next id."""
    row = {c: None for c in _COLUMNS[table]}
    row.update(defaults)
    row.update(fields)
    row["id"] = data["next_id"]
    data["next_id"] += 1
    data["rows"].append(row)
    return row


def _find(data, row_id):
    for r in data["rows"]:
        if r["id"] == row_id:
            return r
    return None


def _sorted(rows, key, desc=False):
    return sorted(rows, key=lambda r: r.get(key) or "", reverse=desc)


def _owner(row):
    """The user a draft or run belongs to. Rows from before accounts existed
    have no user_id and belong to the owner."""
    return row.get("user_id") or tenant.OWNER_ID


def _mine(rows):
    uid = tenant.user_id()
    return [r for r in rows if _owner(r) == uid]


def _find_mine(data, row_id):
    row = _find(data, row_id)
    return row if row and _owner(row) == tenant.user_id() else None


# --- Jobs file (append-only jsonl) ----------------------------------------

def _read_jobs():
    """Returns (rows, good_len): good_len is the byte length of the valid
    prefix, so a caller about to append can chop off a truncated last line."""
    path = DB_DIR / "jobs.jsonl"
    if not path.exists():
        return [], 0
    raw = path.read_bytes()
    lines = raw.splitlines(keepends=True)
    rows, good_len = [], 0
    for i, line in enumerate(lines):
        if not line.strip():
            good_len += len(line)
            continue
        try:
            rows.append(json.loads(line))
        except ValueError as err:
            if i == len(lines) - 1:
                log.warning("Skipping malformed last line of %s: %s", path, err)
                return rows, good_len
            raise _corrupt(path, f"line {i + 1}: {err}") from err
        good_len += len(line)
    return rows, good_len


# --- ATS companies ---------------------------------------------------------

@_locked
def get_ats_companies():
    return [(r["platform"], r["slug"]) for r in _load("ats_companies")["rows"]]


@_locked
def has_ats_companies():
    return bool(_load("ats_companies")["rows"])


@_locked
def upsert_ats_companies(rows):
    """rows: [{company_name, platform, slug}, ...]"""
    if not rows:
        return 0
    data = _load("ats_companies")
    seen = {(r["platform"], r["slug"]) for r in data["rows"]}
    for r in rows:
        key = (r.get("platform"), r.get("slug"))
        if key in seen:
            continue
        seen.add(key)
        _new_row("ats_companies", r, {"verified_at": _now()}, data)
    _save("ats_companies", data)
    return len(rows)


# --- Companies -------------------------------------------------------------

@_locked
def get_company_by_name(name):
    return next((r for r in _load("companies")["rows"]
                 if r["name"] == name), None)


@_locked
def get_company(company_id):
    return _find(_load("companies"), company_id)


@_locked
def upsert_company(name, **fields):
    data = _load("companies")
    existing = next((r for r in data["rows"] if r["name"] == name), None)
    if existing:
        if fields:
            fields["last_updated"] = _now()
            existing.update(fields)
            _save("companies", data)
        return existing
    now = _now()
    row = _new_row("companies", {"name": name, **fields},
                   {"outreach_state": "new", "first_seen": now,
                    "last_updated": now}, data)
    _save("companies", data)
    return row


@_locked
def set_company_state(company_id, state, notes=None):
    data = _load("companies")
    row = _find(data, company_id)
    if row:
        row["outreach_state"] = state
        row["last_updated"] = _now()
        if notes is not None:
            row["notes"] = notes
        _save("companies", data)


@_locked
def companies_by_state(state, limit=200):
    rows = [r for r in _load("companies")["rows"]
            if r["outreach_state"] == state]
    return _sorted(rows, "first_seen")[:limit]


@_locked
def list_companies(limit=500):
    return _sorted(_load("companies")["rows"], "last_updated", True)[:limit]


# --- Jobs ------------------------------------------------------------------

@_locked
def existing_job_uids(uids):
    wanted = set(uids)
    return {r["uid"] for r in _read_jobs()[0] if r["uid"] in wanted}


@_locked
def insert_jobs(rows):
    if not rows:
        return []
    existing, good_len = _read_jobs()
    seen = {r["uid"] for r in existing}
    next_id = max((r["id"] for r in existing), default=0) + 1
    inserted = []
    for r in rows:
        if r["uid"] in seen:
            continue
        seen.add(r["uid"])
        job = {c: None for c in _COLUMNS["jobs"]}
        job.update({"first_seen": _now()})
        job.update(r)
        job["id"] = next_id
        next_id += 1
        inserted.append(job)
    if inserted:
        path = DB_DIR / "jobs.jsonl"
        path.touch()
        with open(path, "r+b") as f:
            f.truncate(good_len)  # drop a crash-truncated last line
            f.seek(good_len)
            if good_len:
                f.seek(good_len - 1)
                if f.read(1) != b"\n":  # last good row lacks its newline
                    f.write(b"\n")
            f.write("".join(json.dumps(j) + "\n" for j in inserted).encode())
            f.flush()
            os.fsync(f.fileno())
    return inserted


@_locked
def get_job(job_id):
    return next((r for r in _read_jobs()[0] if r["id"] == job_id), None)


@_locked
def latest_job_for_company(company_id):
    rows = [r for r in _read_jobs()[0] if r.get("company_id") == company_id]
    return _sorted(rows, "first_seen", True)[0] if rows else None


# --- Contacts --------------------------------------------------------------

@_locked
def get_contact(contact_id):
    return _find(_load("contacts"), contact_id)


@_locked
def insert_contacts(rows):
    if not rows:
        return []
    data = _load("contacts")
    seen = {(r["company_id"], r["email"]) for r in data["rows"]
            if r["email"] is not None}
    inserted = []
    for r in rows:
        key = (r.get("company_id"), r.get("email"))
        if key[1] is not None:
            if key in seen:
                continue
            seen.add(key)
        inserted.append(_new_row(
            "contacts", r, {"verified": False, "created_at": _now()}, data))
    if inserted:
        _save("contacts", data)
    return inserted


@_locked
def update_contact(contact_id, patch):
    data = _load("contacts")
    row = _find(data, contact_id)
    if row:
        row.update(patch)
        _save("contacts", data)


@_locked
def delete_contact(contact_id):
    """Drafts cascade with the contact, as in Postgres."""
    data = _load("contacts")
    data["rows"] = [r for r in data["rows"] if r["id"] != contact_id]
    _save("contacts", data)
    drafts = _load("drafts")
    drafts["rows"] = [r for r in drafts["rows"]
                      if r["contact_id"] != contact_id]
    _save("drafts", drafts)


@_locked
def contacts_for_company(company_id):
    return [r for r in _load("contacts")["rows"]
            if r["company_id"] == company_id]


@_locked
def contacts_without_drafts(limit=100):
    """Contacts with an email that the current user has no draft for yet.
    Contacts are shared; each user drafts to them separately."""
    drafted = {d["contact_id"] for d in _mine(_load("drafts")["rows"])}
    return [c for c in _load("contacts")["rows"]
            if (c.get("email") or "").strip()
            and c["id"] not in drafted][:limit]


# --- Drafts ----------------------------------------------------------------

@_locked
def insert_draft(row):
    data = _load("drafts")
    new = _new_row("drafts", row, {"status": "pending_review",
                                   "user_id": tenant.user_id(),
                                   "created_at": _now()}, data)
    _save("drafts", data)
    return new


@_locked
def get_draft(draft_id):
    return _find_mine(_load("drafts"), draft_id)


@_locked
def update_draft(draft_id, patch):
    data = _load("drafts")
    row = _find_mine(data, draft_id)
    if row:
        row.update(patch)
        _save("drafts", data)


@_locked
def update_draft_if_status(draft_id, patch, statuses):
    data = _load("drafts")
    row = _find_mine(data, draft_id)
    if not row or row["status"] not in list(statuses):
        return None
    row.update(patch)
    _save("drafts", data)
    return row


@_locked
def approve_drafts(draft_ids):
    ids = set(draft_ids)
    data = _load("drafts")
    approved = 0
    for r in _mine(data["rows"]):
        if r["id"] in ids and r["status"] == "pending_review":
            r["status"] = "approved"
            r["reviewed_at"] = _now()
            approved += 1
    if approved:
        _save("drafts", data)
    return approved


@_locked
def claim_draft_for_send(draft_id):
    """Atomically move a draft from 'approved' to 'sending'; None if it was
    not 'approved' (the lock makes a double-send impossible)."""
    data = _load("drafts")
    row = _find_mine(data, draft_id)
    if not row or row["status"] != "approved":
        return None
    row["status"] = "sending"
    _save("drafts", data)
    return row


def _queue_rows():
    """The draft_queue view: the current user's drafts joined to contact +
    company (inner) and job (left)."""
    contacts = {r["id"]: r for r in _load("contacts")["rows"]}
    companies = {r["id"]: r for r in _load("companies")["rows"]}
    jobs = {r["id"]: r for r in _read_jobs()[0]}
    out = []
    for d in _mine(_load("drafts")["rows"]):
        c = contacts.get(d["contact_id"])
        co = companies.get(d["company_id"])
        if not c or not co:
            continue
        j = jobs.get(d["job_id"]) or {}
        out.append({
            "draft_id": d["id"], "subject": d["subject"], "body": d["body"],
            "status": d["status"], "created_at": d["created_at"],
            "error": d["error"],
            "contact_name": c["full_name"], "contact_title": c["title"],
            "contact_email": c["email"], "persona": c["persona"],
            "verified": c["verified"], "linkedin_url": c["linkedin_url"],
            "company_name": co["name"], "company_domain": co["domain"],
            "job_title": j.get("title"), "job_url": j.get("url"),
            "role_category": j.get("role_category"),
        })
    return out


@_locked
def draft_queue(status=None, track=None, limit=200):
    rows = _queue_rows()
    if status:
        rows = [r for r in rows if r["status"] == status]
    if track:
        rows = [r for r in rows if r["role_category"] == track]
    return _sorted(rows, "created_at", True)[:limit]


@_locked
def all_companies():
    return _sorted(_load("companies")["rows"], "id")


@_locked
def all_contacts():
    return _load("contacts")["rows"]


@_locked
def all_jobs():
    return sorted(_read_jobs()[0], key=lambda r: r["id"], reverse=True)


@_locked
def all_drafts():
    return _load("drafts")["rows"]


@_locked
def all_job_descriptions():
    return [r["description"] for r in _read_jobs()[0] if r.get("description")]


@_locked
def count_drafts_by_status():
    counts = {}
    for r in _mine(_load("drafts")["rows"]):
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return counts


@_locked
def count_drafts_by_track():
    counts = {}
    for r in _queue_rows():
        rc = r.get("role_category") or "dev"
        counts[rc] = counts.get(rc, 0) + 1
    return counts


@_locked
def company_tracks(company_ids):
    ids = set(company_ids)
    out = {}
    for r in _read_jobs()[0]:
        rc = r.get("role_category")
        if rc and r.get("company_id") in ids:
            out.setdefault(r["company_id"], set()).add(rc)
    return {cid: sorted(v) for cid, v in out.items()}


@_locked
def sent_today_count():
    start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00+00:00")
    return sum(1 for r in _mine(_load("drafts")["rows"])
               if r["status"] in ("sent", "bounced")
               and (r.get("sent_at") or "") >= start)


# --- Runs ------------------------------------------------------------------

@_locked
def start_run():
    data = _load("runs")
    row = _new_row("runs", {"user_id": tenant.user_id()}, {
        "status": "running", "started_at": _now(), "jobs_fetched": 0,
        "jobs_matched": 0, "companies_new": 0, "contacts_found": 0,
        "drafts_created": 0}, data)
    _save("runs", data)
    return row


@_locked
def finish_run(run_id, **fields):
    fields["finished_at"] = _now()
    data = _load("runs")
    row = _find(data, run_id)
    if row:
        row.update(fields)
        _save("runs", data)


@_locked
def recent_runs(limit=10):
    """The current user's runs, newest first."""
    return _sorted(_mine(_load("runs")["rows"]), "started_at", True)[:limit]


@_locked
def runs_started_today(user_id):
    start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00+00:00")
    return sum(1 for r in _load("runs")["rows"]
               if _owner(r) == user_id and (r.get("started_at") or "") >= start)


# --- Settings --------------------------------------------------------------

def _settings_path():
    """settings.json for the owner (as before accounts), settings_<id>.json
    for everyone else."""
    uid = tenant.user_id()
    return DB_DIR / ("settings.json" if uid == tenant.OWNER_ID
                     else f"settings_{int(uid)}.json")


@_locked
def get_settings():
    saved = _read_json(_settings_path(), {})
    return {**_SETTINGS_DEFAULTS, **saved}


@_locked
def save_settings(patch):
    merged = {**get_settings(), **patch}
    _atomic_write(_settings_path(), json.dumps(merged))


# --- Users and invites -------------------------------------------------------

@_locked
def create_user(row, user_id=None):
    """Emails are unique, compared lower-case. user_id is only given for the
    first admin, who must be user 1 (tenant.OWNER_ID)."""
    data = _load("users")
    email = (row.get("email") or "").lower()
    if any((r.get("email") or "").lower() == email for r in data["rows"]):
        raise ValueError("An account with that email already exists.")
    defaults = {"role": "user", "disabled": False, "created_at": _now(), "name": ""}
    if user_id is not None:
        if _find(data, user_id):
            raise ValueError(f"user {user_id} already exists")
        saved_next = data["next_id"]
        data["next_id"] = user_id
        new = _new_row("users", {**row, "email": email}, defaults, data)
        data["next_id"] = max(saved_next, user_id + 1)
    else:
        data["next_id"] = max(data["next_id"], tenant.OWNER_ID + 1)
        new = _new_row("users", {**row, "email": email}, defaults, data)
    _save("users", data)
    return new


@_locked
def get_user(user_id):
    return _find(_load("users"), user_id)


@_locked
def get_user_by_email(email):
    email = (email or "").lower()
    return next((r for r in _load("users")["rows"]
                 if (r.get("email") or "").lower() == email), None)


@_locked
def list_users():
    return _sorted(_load("users")["rows"], "id")


@_locked
def count_users():
    return len(_load("users")["rows"])


@_locked
def update_user(user_id, patch):
    data = _load("users")
    row = _find(data, user_id)
    if row:
        row.update(patch)
        _save("users", data)
    return row


@_locked
def create_invite(row):
    data = _load("invites")
    new = _new_row("invites", row, {"kind": "invite", "created_at": _now()}, data)
    _save("invites", data)
    return new


@_locked
def get_invite_by_hash(token_hash):
    return next((r for r in _load("invites")["rows"]
                 if r["token_hash"] == token_hash), None)


@_locked
def list_invites():
    return _load("invites")["rows"]


@_locked
def claim_invite(invite_id, used_by=None):
    """Marks the link used; None if it already was (so two tabs can't both
    use one link)."""
    data = _load("invites")
    row = _find(data, invite_id)
    if not row or row.get("used_at"):
        return None
    row["used_at"] = _now()
    row["used_by"] = used_by
    _save("invites", data)
    return row


@_locked
def update_invite(invite_id, patch):
    data = _load("invites")
    row = _find(data, invite_id)
    if row:
        row.update(patch)
        _save("invites", data)


@_locked
def delete_invite(invite_id):
    data = _load("invites")
    data["rows"] = [r for r in data["rows"] if r["id"] != invite_id]
    _save("invites", data)
