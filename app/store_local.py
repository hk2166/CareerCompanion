"""File-based storage backend: the same public functions as app/store.py,
backed by JSON files under DB_DIR.

Layout: one `{"next_id": int, "rows": [...]}` file per table, `settings.json`
for the single settings object, and an append-only `jobs.jsonl`. Every public
function runs under an exclusive file lock on DB_DIR/.lock and reads from disk, so
several processes (web server, pipeline, scripts) can share one directory."""

from filelock import FileLock, Timeout
import functools
import hashlib
import json
import logging
import os
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from app import config
from scraper.sources.util import normalize_date

log = logging.getLogger(__name__)

DB_DIR = config.DATA_DIR / "db"

# Keep the column names of existing local files.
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
    "ats_companies": ["id", "company_name", "platform", "slug", "verified_at"],
    "jobs": ["id", "uid", "company_id", "source", "title", "location", "url",
             "posted_at", "role_category", "seniority_signal", "posting_email",
             "description", "first_seen"],
}

DRAFT_QUEUE_COLUMNS = [
    "draft_id", "subject", "body", "status", "created_at", "error",
    "contact_name", "contact_title", "contact_email", "email_source", "persona", "verified",
    "linkedin_url", "company_name", "company_domain", "job_title", "job_url",
    "role_category", "sender_email", "job_source",
]

_SETTINGS_DEFAULTS = {
    "id": 1, "sender_name": "", "sender_headline": "", "resume_summary": "",
    "tone_instructions": "", "auto_draft": True,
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
        with FileLock(DB_DIR / ".lock"):
            _tls.depth = 1
            try:
                return fn(*args, **kwargs)
            finally:
                _tls.depth = 0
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
        with os.fdopen(fd, "w", encoding="utf-8") as f:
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
        return json.loads(path.read_text(encoding="utf-8"))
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
    return row.get("user_id") or 1


def _mine(rows):
    return [r for r in rows if _owner(r) == 1]


def _find_mine(data, row_id):
    row = _find(data, row_id)
    return row if row and _owner(row) == 1 else None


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
def all_ats_companies():
    return _load("ats_companies")["rows"]


@_locked
def get_ats_companies():
    return [(r["platform"], r["slug"]) for r in all_ats_companies() if r.get("enabled", True)]


@_locked
def set_board_enabled(platform, slug, enabled):
    data = _load("ats_companies")
    for row in data["rows"]:
        if (row["platform"], row["slug"]) == (platform, slug):
            row["enabled"] = enabled
            _save("ats_companies", data)
            return True
    return False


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
    before = len(seen)
    for r in rows:
        key = (r.get("platform"), r.get("slug"))
        if key in seen:
            continue
        seen.add(key)
        _new_row("ats_companies", r, {"verified_at": _now()}, data)
    _save("ats_companies", data)
    return len(seen) - before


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
def ensure_companies(names):
    """Resolve an entire fetch under one lock, saving the company table once."""
    data = _load("companies")
    ids = {c["name"]: c["id"] for c in data["rows"]}
    added = 0
    for name in names:
        if not name or name in ids:
            continue
        now = _now()
        company = _new_row("companies", {"name": name}, {
            "outreach_state": "new", "first_seen": now, "last_updated": now}, data)
        ids[name] = company["id"]
        added += 1
    if added:
        _save("companies", data)
    return ids, added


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
def reserve_contact_retries(limit, max_retries, hours):
    """Reserve eligible misses atomically so two runs cannot retry the same company."""
    if limit <= 0 or max_retries <= 0:
        return []
    data = _load("companies")
    now = datetime.fromisoformat(_now())
    try:
        cutoff = now - timedelta(hours=max(1, hours))
    except OverflowError:
        return []
    existing = {r["company_id"] for r in _load("contacts")["rows"]}
    existing.update(d.get("company_id") for d in _load("drafts")["rows"])
    due = []
    for row in data["rows"]:
        if (row["outreach_state"] != "no_contact" or row["id"] in existing
                or row.get("contact_retries", 0) >= max_retries):
            continue
        last = row.get("last_updated") or row["first_seen"]
        if not last:
            continue
        try:
            attempted = datetime.fromisoformat(last)
            if attempted.tzinfo is None:
                attempted = attempted.replace(tzinfo=timezone.utc)
            if attempted <= cutoff:
                due.append(row)
        except ValueError:
            continue
    # Most recently missed companies first on an upgrade, then rotate retries.
    due.sort(key=lambda r: r.get("last_updated") or "", reverse=True)
    due.sort(key=lambda r: r.get("contact_retries", 0))
    selected = due[:limit]
    for row in selected:
        row["contact_retries"] = row.get("contact_retries", 0) + 1
        row["last_updated"] = now.isoformat()
    if selected:
        _save("companies", data)
    return selected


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


def _job_rank(job):
    # A known publication date wins over an undated listing. Ties and missing
    # or malformed dates fall back to discovery time and then insertion ID.
    posted = normalize_date(job.get("posted_at"))
    try:
        dt = datetime.fromisoformat(posted)
        published = dt.replace(tzinfo=dt.tzinfo or timezone.utc).timestamp()
    except (ValueError, OverflowError, OSError):
        published = float("-inf")
    return published, job.get("first_seen") or "", job["id"]


@_locked
def latest_jobs(company_ids):
    wanted = set(company_ids)
    latest = {}
    for row in _read_jobs()[0]:
        cid = row.get("company_id")
        if cid in wanted and (cid not in latest or _job_rank(row) > _job_rank(latest[cid])):
            latest[cid] = row
    return latest


def latest_job_for_company(company_id):
    return latest_jobs([company_id]).get(company_id)


@_locked
def manual_jobs(limit=50):
    rows = [r for r in _read_jobs()[0] if r.get("source") == "newsletter"
            and r.get("company_id") is None]
    return sorted(rows, key=_job_rank, reverse=True)[:limit]


# --- Contacts --------------------------------------------------------------

@_locked
def get_contact(contact_id):
    return _find(_load("contacts"), contact_id)


@_locked
def insert_contacts(rows, *, unique_addresses=False):
    if not rows:
        return []
    data = _load("contacts")
    def address_key(row):
        email = row.get("email")
        if unique_addresses and email:
            return (None, email.strip().casefold())
        return (row.get("company_id"), email)

    seen = {address_key(r) for r in data["rows"] if r["email"] is not None}
    inserted = []
    for r in rows:
        key = address_key(r)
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
        if "email" in patch and patch["email"] != row.get("email"):
            drafts = _load("drafts")
            affected = [d for d in drafts["rows"] if d.get("contact_id") == contact_id]
            if any(d["status"] in ("sending", "uncertain", "sent", "bounced") for d in affected):
                raise ValueError("Keep the original address for delivered or in-flight drafts.")
            for d in affected:
                if d["status"] in ("approved", "pending_review"):
                    d.update(status="pending_review", reviewed_at=None,
                             error="Recipient changed. Review the new address before approving.")
            # Invalidate approvals before publishing the new address.
            _save("drafts", drafts)
        row.update(patch)
        _save("contacts", data)


@_locked
def delete_contact(contact_id):
    """Cleanup must not remove delivery records that appeared during validation."""
    drafts = _load("drafts")
    if any(r["contact_id"] == contact_id and r["status"] in
           ("sending", "sent", "uncertain", "bounced") for r in drafts["rows"]):
        return False
    data = _load("contacts")
    data["rows"] = [r for r in data["rows"] if r["id"] != contact_id]
    _save("contacts", data)
    drafts["rows"] = [r for r in drafts["rows"]
                      if r["contact_id"] != contact_id]
    _save("drafts", drafts)


@_locked
def contacts_for_company(company_id):
    return [r for r in _load("contacts")["rows"]
            if r["company_id"] == company_id]


@_locked
def contacts_without_drafts(limit=100):
    """Filter against all local drafts before limiting the candidate set."""
    drafted = {d["contact_id"] for d in _mine(_load("drafts")["rows"])}
    return [c for c in _load("contacts")["rows"]
            if (c.get("email") or "").strip()
            and c["id"] not in drafted][:limit]


# --- Drafts ----------------------------------------------------------------

@_locked
def insert_draft(row):
    data = _load("drafts")
    new = _new_row("drafts", row, {"status": "pending_review",
                                   "user_id": 1,
                                   "created_at": _now()}, data)
    _save("drafts", data)
    return new


@_locked
def insert_pending_draft(row):
    """Recheck under lock after the model call, including concurrent CLI runs."""
    if any(d.get("contact_id") == row["contact_id"] for d in _mine(_load("drafts")["rows"])):
        return None
    return insert_draft({**row, "status": "pending_review"})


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


def review_version(row):
    """Fingerprint what the reviewer saw, including the recipient and warnings."""
    fields = ("subject", "body", "contact_email", "company_name", "job_title",
              "role_category", "error", "status")
    return hashlib.sha256(json.dumps([row.get(k) for k in fields]).encode()).hexdigest()


@_locked
def approve_reviewed(draft_id, version, subject, body):
    row = next((r for r in _queue_rows() if r["draft_id"] == draft_id), None)
    if not row or review_version(row) != version:
        return None
    return update_draft_if_status(draft_id, {
        "subject": subject.strip(), "body": body.strip(),
        "reviewed_at": _now(), "status": "approved", "error": None,
    }, ["pending_review"])


@_locked
def approve_drafts(draft_ids, versions=None):
    ids = set(draft_ids)
    if versions is not None:
        ids = {row["draft_id"] for row in _queue_rows()
               if row["draft_id"] in ids and versions.get(row["draft_id"]) == review_version(row)}
    data = _load("drafts")
    approved = 0
    for r in _mine(data["rows"]):
        if r["id"] in ids and r["status"] == "pending_review" and not r.get("error"):
            r.update(status="approved", reviewed_at=_now())
            approved += 1
    if approved:
        _save("drafts", data)
    return approved


class DailyCapReached(RuntimeError):
    """No remaining capacity, including deliveries awaiting confirmation."""


# The first dashboard edit persists the original sender alongside new accounts.
# This file stores only metadata. New passwords live in the OS keyring.
def _senders():
    saved = _read_json(DB_DIR / "senders.json", None)
    if saved is None:
        oauth = config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET and config.GOOGLE_REFRESH_TOKEN
        if not oauth and not (config.SENDER_EMAIL and config.GMAIL_APP_PASSWORD):
            return []
        address = config.SENDER_EMAIL or "me"
        return [{"id": "legacy-" + hashlib.sha256(address.lower().encode()).hexdigest()[:16],
                 "email": address, "legacy": True, "cap": 500, "enabled": True}]
    return saved


def mailbox(address):
    local, _, domain = address.strip().casefold().partition("@")
    if domain in ("gmail.com", "googlemail.com"):
        return local.partition("+")[0].replace(".", "") + "@gmail.com"
    return address.strip().casefold()


@_locked
def change_sender(account_id, replacement):
    """Add, change or remove an account. A removed ID must never be reused."""
    rows = _senders()
    old = next((r for r in rows if r["id"] == account_id), None)
    if account_id and not old:
        raise ValueError("Sender changed. Refresh Settings and try again.")
    if replacement is None:
        rows.remove(old)
    else:
        if any(mailbox(r["email"]) == mailbox(replacement["email"]) for r in rows if r is not old):
            raise ValueError("This Gmail account is already listed. Edit its existing row.")
        if old:
            rows[rows.index(old)] = replacement
        else:
            rows.append(replacement)
    _atomic_write(DB_DIR / "senders.json", json.dumps(rows))
    return old


def _sender_accounts(data, now):
    """Count the last 24 hours per mailbox, even after removing and re-adding it."""
    cutoff = (datetime.fromisoformat(now) - timedelta(hours=24)).isoformat()
    usage = {}
    for draft in _mine(data["rows"]):
        status = draft["status"]
        if status in ("sent", "bounced"):
            if (draft.get("sent_at") or "") <= cutoff:
                continue
        elif status == "uncertain":
            if (draft.get("claimed_at") or now) <= cutoff:
                continue
        elif status != "sending":
            continue
        key = mailbox(draft.get("sender_email") or config.SENDER_EMAIL or "me")
        usage[key] = usage.get(key, 0) + 1
    accounts = []
    for row in _senders():
        used = usage.get(mailbox(row["email"]), 0)
        active = row["enabled"] and (not row["legacy"] or
                                    row["email"] == (config.SENDER_EMAIL or "me"))
        accounts.append({**row, "used": used, "remaining": max(0, row["cap"] - used) if active else 0})
    return accounts


@_locked
def sender_accounts():
    return _sender_accounts(_load("drafts"), _now())


@contextmanager
def delivery_lock(draft_id):
    """A process exit releases this lock even if the draft is still 'sending'.
    Never hold the database lock over a network call."""
    DB_DIR.mkdir(parents=True, exist_ok=True)
    lock = FileLock(DB_DIR / f".delivery-{int(draft_id)}")
    try:
        lock.acquire(timeout=0)
    except Timeout:
        yield False
        return
    try:
        yield True
    finally:
        lock.release()


@_locked
def claim_draft_for_send(draft_id, sender_ids=None):
    """Claim a draft and reserve its daily slot in one cross-process transaction."""
    data = _load("drafts")
    row = _find_mine(data, draft_id)
    if not row or row["status"] != "approved":
        return None
    now = _now()
    cap = get_settings()["daily_send_cap"]
    used = _used_slots(data, now[:10], include_pending=True)
    if used >= cap:
        raise DailyCapReached(f"Daily cap reached ({used}/{cap} sent or reserved today).")
    accounts = {a["id"]: a for a in _sender_accounts(data, now)}
    if accounts or sender_ids is not None or (DB_DIR / "senders.json").exists():
        order = sender_ids if sender_ids is not None else accounts
        account = next((accounts[i] for i in order if i in accounts and accounts[i]["remaining"]), None)
        if not account:
            raise DailyCapReached("Daily cap reached or no confirmed sender is available.")
        row.update(sender_id=account["id"], sender_email=account["email"])
    row.update(status="sending", claimed_at=now)
    _save("drafts", data)
    return row


@_locked
def delivery_allowed(draft_id):
    """Recheck the cap after the potentially slow address lookup. If the cap
    fell during validation, do not submit a message beyond the new limit."""
    data = _load("drafts")
    row = _find_mine(data, draft_id)
    if row is None or row["status"] != "sending":
        return False
    now = _now()
    used = _used_slots(data, now[:10], include_pending=True)
    allowed = used <= get_settings()["daily_send_cap"]
    if row.get("sender_id"):
        allowed = allowed and any(
            a["id"] == row["sender_id"] and a["enabled"] and a["used"] <= a["cap"]
            and (not a["legacy"] or a["email"] == (config.SENDER_EMAIL or "me"))
            for a in _sender_accounts(data, now))
    if not allowed:
        row.update(status="approved", error="Daily cap changed. Left approved.")
        _save("drafts", data)
        return False
    return True


def resolve_delivery(draft_id, delivered):
    """Only the reviewer can resolve a lost delivery acknowledgement."""
    with delivery_lock(draft_id) as acquired:
        if not acquired:
            return None
        row = get_draft(draft_id)
        if not row:
            return None
        patch = ({"status": "sent", "sent_at": row.get("claimed_at") or _now(),
                  "error": None} if delivered else {
                      "status": "pending_review", "reviewed_at": None,
                      "error": "Confirmed absent from Gmail Sent. Review before retrying."})
        updated = update_draft_if_status(draft_id, patch, ["sending", "uncertain"])
        if delivered and updated:
            set_company_state(row["company_id"], "contacted")
        return updated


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
            "sender_email": d.get("sender_email"),
            "job_source": j.get("source"),
            "contact_name": c["full_name"], "contact_title": c["title"],
            "contact_email": c["email"], "persona": c["persona"],
            "email_source": c.get("email_source"),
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
    return sorted(_read_jobs()[0], key=_job_rank, reverse=True)


@_locked
def all_drafts():
    return _mine(_load("drafts")["rows"])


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


def _used_slots(data, day, include_pending=False):
    total = 0
    for row in _mine(data["rows"]):
        if row["status"] in ("sent", "bounced"):
            total += (row.get("sent_at") or "")[:10] == day
        elif include_pending and row["status"] in ("sending", "uncertain"):
            # A running delivery can cross UTC midnight. An interrupted legacy
            # claim without a timestamp needs manual confirmation.
            total += row["status"] == "sending" or (row.get("claimed_at") or day)[:10] == day
    return total


@_locked
def used_today_count():
    """Include reservations when calculating the next batch size."""
    return _used_slots(_load("drafts"), _now()[:10], include_pending=True)


@_locked
def sent_today_count():
    return _used_slots(_load("drafts"), _now()[:10])


# --- Runs ------------------------------------------------------------------

@_locked
def start_run():
    data = _load("runs")
    row = _new_row("runs", {"user_id": 1}, {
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


# --- Settings --------------------------------------------------------------


@_locked
def get_settings():
    saved = _read_json(DB_DIR / "settings.json", {})
    return {**_SETTINGS_DEFAULTS, **config.limit_defaults(), **saved}


@_locked
def save_settings(patch):
    # A profile-only save must not freeze defaults or overwrite other settings.
    saved = _read_json(DB_DIR / "settings.json", {})
    merged = {**saved, **patch}
    defaults = config.limit_defaults()
    limits = {**defaults, **merged}
    for key in defaults:
        if type(limits[key]) is not int or limits[key] < 0:
            raise ValueError(f"{key.replace('_', ' ').capitalize()} must be a whole number of 0 or more.")
    if limits["send_gap_min"] > limits["send_gap_max"]:
        raise ValueError("Minimum delay cannot be greater than maximum delay.")
    if "cv_file" in patch:
        from app import profiles
        profiles.validate_staged_cv(patch["cv_file"])
    _atomic_write(DB_DIR / "settings.json", json.dumps(merged))


@_locked
def save_schedule(hours, mode):
    if hours not in (0, 6, 12, 24) or mode not in ("search", "enrich", "draft"):
        raise ValueError("Choose a valid search interval and action.")
    due = datetime.fromisoformat(_now()) + timedelta(hours=hours)
    save_settings({"schedule_hours": hours, "schedule_mode": mode,
                   "next_search": due.isoformat() if hours else ""})


@_locked
def reserve_search():
    """Claim one due search across restarts or processes. Never replay a backlog."""
    settings = get_settings()
    due = settings.get("next_search")
    if not settings.get("schedule_hours") or not due or due > _now():
        return None
    save_schedule(settings["schedule_hours"], settings["schedule_mode"])
    return settings
