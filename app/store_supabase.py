"""All Supabase reads/writes live here, so the rest of the app never
touches the client directly."""

import functools
import time
from datetime import datetime, timezone

import httpx
from supabase import create_client

from app import config, tenant

_client = None


def db():
    global _client
    if _client is None:
        url, key = config.require_supabase()
        _client = create_client(url, key)
    return _client


def _reset_client():
    """Drop the cached client so the next db() call builds a fresh
    connection pool -- the fix for a server-side-closed keep-alive."""
    global _client
    _client = None


_RETRY_ATTEMPTS = 3
_RETRY_BACKOFF = 1.5  # seconds; grows linearly per attempt


def _retryable(fn):
    """Retry transient connection failures against Supabase.

    The pipeline can spend minutes on enrichment between two Supabase
    queries; Supabase (or a proxy) closes the idle pooled connection in the
    meantime, and the next query dies with httpx.RemoteProtocolError
    'Server disconnected'. That error means the request never reached the
    server, so retrying on a fresh client is safe -- including for inserts.
    httpx.TransportError covers the whole family (RemoteProtocolError,
    ConnectError, ReadError, timeouts)."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        for attempt in range(_RETRY_ATTEMPTS):
            try:
                return fn(*args, **kwargs)
            except (httpx.TransportError, ConnectionError):
                if attempt == _RETRY_ATTEMPTS - 1:
                    raise
                _reset_client()
                time.sleep(_RETRY_BACKOFF * (attempt + 1))
    return wrapper


def _now():
    return datetime.now(timezone.utc).isoformat()


# --- ATS companies --------------------------------------------------------

def has_ats_companies():
    res = db().table("ats_companies").select("id").limit(1).execute()
    return bool(res.data)


def get_ats_companies():
    """Returns [(platform, slug), ...] for every tracked board.
    Paged because Supabase caps a single select at 1000 rows and this table
    holds thousands."""
    out, page, size = [], 0, 1000
    while True:
        res = (db().table("ats_companies")
               .select("platform,slug")
               .range(page * size, page * size + size - 1)
               .execute())
        rows = res.data or []
        out.extend((r["platform"], r["slug"]) for r in rows)
        if len(rows) < size:
            return out
        page += 1


def upsert_ats_companies(rows):
    """rows: [{company_name, platform, slug}, ...]"""
    if not rows:
        return 0
    total = 0
    for i in range(0, len(rows), 500):
        chunk = rows[i:i + 500]
        db().table("ats_companies").upsert(
            chunk, on_conflict="platform,slug", ignore_duplicates=True
        ).execute()
        total += len(chunk)
    return total


# --- Companies ------------------------------------------------------------

def get_company_by_name(name):
    res = (db().table("companies").select("*")
           .eq("name", name).limit(1).execute())
    return (res.data or [None])[0]


def get_company(company_id):
    res = (db().table("companies").select("*")
           .eq("id", company_id).limit(1).execute())
    return (res.data or [None])[0]


def upsert_company(name, **fields):
    existing = get_company_by_name(name)
    if existing:
        if fields:
            fields["last_updated"] = _now()
            db().table("companies").update(fields).eq("id", existing["id"]).execute()
            existing.update(fields)
        return existing
    payload = {"name": name, "last_updated": _now(), **fields}
    res = db().table("companies").insert(payload).execute()
    return res.data[0]


def set_company_state(company_id, state, notes=None):
    patch = {"outreach_state": state, "last_updated": _now()}
    if notes is not None:
        patch["notes"] = notes
    db().table("companies").update(patch).eq("id", company_id).execute()


def companies_by_state(state, limit=200):
    res = (db().table("companies").select("*")
           .eq("outreach_state", state)
           .order("first_seen", desc=False)
           .limit(limit).execute())
    return res.data or []


def list_companies(limit=500):
    res = (db().table("companies").select("*")
           .order("last_updated", desc=True).limit(limit).execute())
    return res.data or []


# --- Jobs -----------------------------------------------------------------

def existing_job_uids(uids):
    """Which of these uids do we already have? Chunked to keep the query
    under Postgres' parameter limit."""
    found = set()
    uids = list(uids)
    for i in range(0, len(uids), 300):
        chunk = uids[i:i + 300]
        res = db().table("jobs").select("uid").in_("uid", chunk).execute()
        found.update(r["uid"] for r in (res.data or []))
    return found


def insert_jobs(rows):
    if not rows:
        return []
    inserted = []
    for i in range(0, len(rows), 200):
        chunk = rows[i:i + 200]
        res = db().table("jobs").upsert(
            chunk, on_conflict="uid", ignore_duplicates=True
        ).execute()
        inserted.extend(res.data or [])
    return inserted


def get_job(job_id):
    res = db().table("jobs").select("*").eq("id", job_id).limit(1).execute()
    return (res.data or [None])[0]


def latest_job_for_company(company_id):
    res = (db().table("jobs").select("*")
           .eq("company_id", company_id)
           .order("first_seen", desc=True).limit(1).execute())
    return (res.data or [None])[0]


# --- Contacts -------------------------------------------------------------

def get_contact(contact_id):
    res = (db().table("contacts").select("*")
           .eq("id", contact_id).limit(1).execute())
    return (res.data or [None])[0]


def insert_contacts(rows):
    if not rows:
        return []
    res = db().table("contacts").upsert(
        rows, on_conflict="company_id,email", ignore_duplicates=True
    ).execute()
    return res.data or []


def update_contact(contact_id, patch):
    db().table("contacts").update(patch).eq("id", contact_id).execute()


def delete_contact(contact_id):
    """Only for a contact with no drafts -- drafts cascade with it."""
    db().table("contacts").delete().eq("id", contact_id).execute()


def contacts_for_company(company_id):
    res = (db().table("contacts").select("*")
           .eq("company_id", company_id).execute())
    return res.data or []


def contacts_without_drafts(limit=100):
    """Contacts that have an email but no draft from the current user yet
    (contacts are shared; each user drafts to them separately).

    Bounded: instead of pulling the entire drafts table (which grows without
    limit), we only ask the drafts table which of THESE candidate contacts
    already have a draft. Cost scales with the candidate set, not with history.
    """
    res = (db().table("contacts").select("*")
           .not_.is_("email", "null")
           .limit(1000).execute())
    contacts = [c for c in (res.data or []) if (c.get("email") or "").strip()]
    if not contacts:
        return []
    ids = [c["id"] for c in contacts]
    drafted_ids = set()
    for i in range(0, len(ids), 300):
        chunk = ids[i:i + 300]
        d = (db().table("drafts").select("contact_id")
             .eq("user_id", tenant.user_id())
             .in_("contact_id", chunk).execute())
        drafted_ids.update(x["contact_id"] for x in (d.data or []))
    return [c for c in contacts if c["id"] not in drafted_ids][:limit]


# --- Drafts ---------------------------------------------------------------

def _my_drafts(query):
    """Every draft read or write is limited to the current user's drafts, so
    one user can't see or send another's by guessing an id."""
    return query.eq("user_id", tenant.user_id())


def insert_draft(row):
    res = db().table("drafts").insert({"user_id": tenant.user_id(), **row}).execute()
    return res.data[0]


def get_draft(draft_id):
    res = _my_drafts(db().table("drafts").select("*").eq("id", draft_id)).limit(1).execute()
    return (res.data or [None])[0]


def update_draft(draft_id, patch):
    _my_drafts(db().table("drafts").update(patch).eq("id", draft_id)).execute()


def update_draft_if_status(draft_id, patch, statuses):
    """Apply patch only while the draft is in one of `statuses`. Returns the
    updated row, or None if the draft had already moved on (e.g. sent)."""
    res = _my_drafts(db().table("drafts").update(patch)
                     .eq("id", draft_id).in_("status", list(statuses))).execute()
    return (res.data or [None])[0]


def approve_drafts(draft_ids):
    """Bulk approve. Only drafts still awaiting review move -- one sent or
    rejected meanwhile is left alone. Returns how many were approved."""
    ids, approved = list(draft_ids), 0
    for i in range(0, len(ids), 300):
        res = _my_drafts(db().table("drafts")
                         .update({"status": "approved", "reviewed_at": _now()})
                         .in_("id", ids[i:i + 300]).eq("status", "pending_review")).execute()
        approved += len(res.data or [])
    return approved


def claim_draft_for_send(draft_id):
    """Atomically move a draft from 'approved' to 'sending'. Returns the row if
    THIS call won the claim, or None if the draft wasn't 'approved' anymore
    (already sent, or claimed by a concurrent request). The conditional update
    (status='approved' in the WHERE) is what makes it a lock: two interleaved
    send requests can't both win, so a draft can't be emailed twice."""
    res = _my_drafts(db().table("drafts").update({"status": "sending"})
                     .eq("id", draft_id).eq("status", "approved")).execute()
    return (res.data or [None])[0]


def draft_queue(status=None, track=None, limit=200):
    q = _my_drafts(db().table("draft_queue").select("*"))
    if status:
        q = q.eq("status", status)
    if track:
        q = q.eq("role_category", track)
    res = q.order("created_at", desc=True).limit(limit).execute()
    return res.data or []


def _select_all(table, columns, order=None, desc=False, filters=None):
    """Every row of a table/view, paged -- a bare select is capped at 1000
    rows by Supabase, which silently undercounts once the table grows.
    Pass a unique `order` column when row order matters: it also keeps the
    pages from overlapping."""
    out, page, size = [], 0, 1000
    while True:
        q = db().table(table).select(columns)
        for col, val in (filters or {}).items():
            q = q.eq(col, val)
        if order:
            q = q.order(order, desc=desc)
        res = q.range(page * size, page * size + size - 1).execute()
        rows = res.data or []
        out.extend(rows)
        if len(rows) < size:
            return out
        page += 1


def all_companies():
    """Every company, oldest first -- for the CSV export (app/export.py)."""
    return _select_all("companies", "*", order="id")


def all_contacts():
    """Every contact -- for the CSV export."""
    return _select_all("contacts", "*", order="id")


def all_jobs():
    """Every job's export columns, newest first -- for the CSV export."""
    return _select_all("jobs", "company_id,title,location,url,posted_at",
                       order="id", desc=True)


def all_drafts():
    """Every draft's id, contact, company and status -- for
    scripts/check_emails.py."""
    return _select_all("drafts", "id,user_id,contact_id,company_id,status", order="id")


def all_job_descriptions():
    """Every scraped job description -- the corpus scripts/build_common_words.py
    learns job-posting boilerplate from."""
    return [r["description"] for r in _select_all("jobs", "description")
            if r.get("description")]


def count_drafts_by_status():
    counts = {}
    for row in _select_all("drafts", "status", order="id",
                           filters={"user_id": tenant.user_id()}):
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return counts


def count_drafts_by_track():
    """How many drafts fall under each resume track. Read from the draft_queue
    view since role_category lives on the joined job, not the draft row."""
    counts = {}
    for row in _select_all("draft_queue", "role_category", order="draft_id",
                           filters={"user_id": tenant.user_id()}):
        rc = row.get("role_category") or "dev"
        counts[rc] = counts.get(rc, 0) + 1
    return counts


def company_tracks(company_ids):
    """Map company_id -> sorted list of distinct resume tracks across its jobs.
    Bounded to the given ids (chunked), so it stays cheap for a page of
    companies rather than scanning the whole jobs table."""
    ids = list(company_ids)
    out = {}
    for i in range(0, len(ids), 300):
        chunk = ids[i:i + 300]
        res = (db().table("jobs").select("company_id, role_category")
               .in_("company_id", chunk).execute())
        for r in (res.data or []):
            rc = r.get("role_category")
            if rc:
                out.setdefault(r["company_id"], set()).add(rc)
    return {cid: sorted(v) for cid, v in out.items()}


def sent_today_count():
    """Includes sends later found to have bounced: they went out, and the
    cap is there to protect sender reputation, which bounces hurt most."""
    start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00+00:00")
    res = _my_drafts(db().table("drafts").select("id", count="exact")
                     .in_("status", ["sent", "bounced"]).gte("sent_at", start)).execute()
    return res.count or 0


# --- Runs -----------------------------------------------------------------

def start_run():
    res = db().table("runs").insert({"status": "running",
                                     "user_id": tenant.user_id()}).execute()
    return res.data[0]


def finish_run(run_id, **fields):
    fields["finished_at"] = _now()
    db().table("runs").update(fields).eq("id", run_id).execute()


def recent_runs(limit=10):
    """The current user's runs, newest first."""
    res = (db().table("runs").select("*").eq("user_id", tenant.user_id())
           .order("started_at", desc=True).limit(limit).execute())
    return res.data or []


def runs_started_today(user_id):
    start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00+00:00")
    res = (db().table("runs").select("id", count="exact")
           .eq("user_id", user_id).gte("started_at", start).execute())
    return res.count or 0


# --- Settings -------------------------------------------------------------
# One app_settings row per user, keyed by the user's id (the owner's is the
# original row 1).

def get_settings():
    res = (db().table("app_settings").select("*")
           .eq("id", tenant.user_id()).limit(1).execute())
    return (res.data or [{}])[0]


def save_settings(patch):
    db().table("app_settings").upsert({**patch, "id": tenant.user_id()}).execute()


# --- Users and invites -------------------------------------------------------

def create_user(row, user_id=None):
    """user_id is only given for the first admin, who must be user 1."""
    row = {**row, "email": (row.get("email") or "").lower()}
    if get_user_by_email(row["email"]):
        raise ValueError("An account with that email already exists.")
    if user_id is not None:
        row["id"] = user_id
    res = db().table("app_users").insert(row).execute()
    return res.data[0]


def get_user(user_id):
    res = db().table("app_users").select("*").eq("id", user_id).limit(1).execute()
    return (res.data or [None])[0]


def get_user_by_email(email):
    res = (db().table("app_users").select("*")
           .eq("email", (email or "").lower()).limit(1).execute())
    return (res.data or [None])[0]


def list_users():
    return _select_all("app_users", "*", order="id")


def count_users():
    res = db().table("app_users").select("id", count="exact").limit(1).execute()
    return res.count or 0


def update_user(user_id, patch):
    res = db().table("app_users").update(patch).eq("id", user_id).execute()
    return (res.data or [None])[0]


def create_invite(row):
    res = db().table("invites").insert(row).execute()
    return res.data[0]


def get_invite_by_hash(token_hash):
    res = (db().table("invites").select("*")
           .eq("token_hash", token_hash).limit(1).execute())
    return (res.data or [None])[0]


def list_invites():
    return _select_all("invites", "*", order="id")


def claim_invite(invite_id, used_by=None):
    """Marks the link used; None if it already was. The used_at-is-null
    condition makes this a lock, so one link can't make two accounts."""
    res = (db().table("invites").update({"used_at": _now(), "used_by": used_by})
           .eq("id", invite_id).is_("used_at", "null").execute())
    return (res.data or [None])[0]


def update_invite(invite_id, patch):
    db().table("invites").update(patch).eq("id", invite_id).execute()


def delete_invite(invite_id):
    db().table("invites").delete().eq("id", invite_id).execute()


# ---------------------------------------------------------------------------
# Wrap every public function above with the transient-connection retry, so a
# 'Server disconnected' mid-pipeline recovers instead of failing the run.
# Applies automatically to any function added later in this module.
# ---------------------------------------------------------------------------
import sys as _sys  # noqa: E402

_module = _sys.modules[__name__]
for _name, _obj in list(vars(_module).items()):
    if (callable(_obj) and not _name.startswith("_")
            and getattr(_obj, "__module__", None) == __name__
            and _name != "db"):
        setattr(_module, _name, _retryable(_obj))
