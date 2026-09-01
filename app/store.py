"""All Supabase reads/writes live here, so the rest of the app never
touches the client directly."""

from datetime import datetime, timezone

from supabase import create_client

from app import config

_client = None


def db():
    global _client
    if _client is None:
        url, key = config.require_supabase()
        _client = create_client(url, key)
    return _client


def _now():
    return datetime.now(timezone.utc).isoformat()


# --- ATS companies --------------------------------------------------------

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
    """Paged so a limit above Supabase's 1000-row cap actually returns that
    many -- the run form allows up to 2000 companies per run."""
    out, page, size = [], 0, 1000
    while len(out) < limit:
        res = (db().table("companies").select("*")
               .eq("outreach_state", state)
               .order("first_seen", desc=False)
               .range(page * size, page * size + size - 1).execute())
        rows = res.data or []
        out.extend(rows)
        if len(rows) < size:
            break
        page += 1
    return out[:limit]


def list_companies(limit=500):
    res = (db().table("companies").select("*")
           .order("last_updated", desc=True).limit(limit).execute())
    return res.data or []


def all_companies_paginated():
    """Every company, no cap -- for CSV export. Paged past Supabase's
    1000-row default limit."""
    out, page, size = [], 0, 1000
    while True:
        res = (db().table("companies").select("*")
               .order("first_seen", desc=False)
               .range(page * size, page * size + size - 1).execute())
        rows = res.data or []
        out.extend(rows)
        if len(rows) < size:
            return out
        page += 1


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


def latest_job_for_company(company_id):
    res = (db().table("jobs").select("*")
           .eq("company_id", company_id)
           .order("first_seen", desc=True).limit(1).execute())
    return (res.data or [None])[0]


def all_jobs_paginated():
    """Every job row (just the export-relevant columns), no cap -- for CSV
    export. Paged past Supabase's 1000-row default limit."""
    out, page, size = [], 0, 1000
    cols = "company_id,title,location,url,posted_at"
    while True:
        res = (db().table("jobs").select(cols)
               .order("first_seen", desc=True)
               .range(page * size, page * size + size - 1).execute())
        rows = res.data or []
        out.extend(rows)
        if len(rows) < size:
            return out
        page += 1


# --- Contacts -------------------------------------------------------------

def insert_contacts(rows):
    if not rows:
        return []
    # Conflict key includes full_name (not just company_id+email) because a
    # named contact is kept even without a revealed email now that there's
    # no second email-finder tier -- two different people at the same
    # company can both legitimately have email=''.
    res = db().table("contacts").upsert(
        rows, on_conflict="company_id,email,full_name", ignore_duplicates=True
    ).execute()
    return res.data or []


def contacts_for_company(company_id):
    res = (db().table("contacts").select("*")
           .eq("company_id", company_id).execute())
    return res.data or []


def all_contacts_paginated():
    """Every contact row, no cap -- for CSV export. Paged past Supabase's
    1000-row default limit."""
    out, page, size = [], 0, 1000
    while True:
        res = (db().table("contacts").select("*")
               .order("company_id", desc=False)
               .range(page * size, page * size + size - 1).execute())
        rows = res.data or []
        out.extend(rows)
        if len(rows) < size:
            return out
        page += 1


def contacts_without_drafts(limit=100):
    """Contacts that have an email but no draft yet. Both reads are paged
    past Supabase's 1000-row cap: an unpaged read here meant contacts past
    row 1000 never got drafted, and -- worse -- once there were more than
    1000 drafts the dedupe set was silently incomplete, so already-drafted
    contacts got drafted AGAIN (duplicate outreach)."""
    contacts, page, size = [], 0, 1000
    while True:
        res = (db().table("contacts").select("*")
               .neq("email", "")           # excludes '' and NULL
               .order("id", desc=False)
               .range(page * size, page * size + size - 1).execute())
        rows = res.data or []
        contacts.extend(c for c in rows if (c.get("email") or "").strip())
        if len(rows) < size:
            break
        page += 1
    if not contacts:
        return []

    drafted_ids, page = set(), 0
    while True:
        res = (db().table("drafts").select("contact_id")
               .order("id", desc=False)
               .range(page * size, page * size + size - 1).execute())
        rows = res.data or []
        drafted_ids.update(d["contact_id"] for d in rows
                           if d.get("contact_id") is not None)
        if len(rows) < size:
            break
        page += 1

    return [c for c in contacts if c["id"] not in drafted_ids][:limit]


# --- Drafts ---------------------------------------------------------------

def insert_draft(row):
    res = db().table("drafts").insert(row).execute()
    return res.data[0]


def get_draft(draft_id):
    res = db().table("drafts").select("*").eq("id", draft_id).limit(1).execute()
    return (res.data or [None])[0]


def update_draft(draft_id, patch):
    db().table("drafts").update(patch).eq("id", draft_id).execute()


def draft_queue(status=None, limit=200):
    q = db().table("draft_queue").select("*")
    if status:
        q = q.eq("status", status)
    res = q.order("created_at", desc=True).limit(limit).execute()
    return res.data or []


def count_drafts_by_status():
    """Paged past the 1000-row cap so the dashboard counts stay truthful
    once the draft table grows."""
    counts, page, size = {}, 0, 1000
    while True:
        res = (db().table("drafts").select("status")
               .order("id", desc=False)
               .range(page * size, page * size + size - 1).execute())
        rows = res.data or []
        for row in rows:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        if len(rows) < size:
            return counts
        page += 1


def sent_today_count():
    start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00+00:00")
    res = (db().table("drafts").select("id", count="exact")
           .eq("status", "sent").gte("sent_at", start).execute())
    return res.count or 0


# --- Runs -----------------------------------------------------------------

def start_run():
    res = db().table("runs").insert({"status": "running"}).execute()
    return res.data[0]


def finish_run(run_id, **fields):
    fields["finished_at"] = _now()
    db().table("runs").update(fields).eq("id", run_id).execute()


def recent_runs(limit=10):
    res = (db().table("runs").select("*")
           .order("started_at", desc=True).limit(limit).execute())
    return res.data or []


def mark_abandoned_runs():
    """Single worker by design (render.yaml pins --workers 1), so at process
    start no run can genuinely be in flight: any row still 'running' means a
    restart/redeploy (or --reload during dev) killed the background thread
    before finish_run() ran. Flip them to failed so they don't sit 'running'
    forever in the dashboard. Returns how many were cleaned up."""
    res = (db().table("runs")
           .update({"status": "failed", "finished_at": _now(),
                    "log": "abandoned: server restarted mid-run"})
           .eq("status", "running").execute())
    return len(res.data or [])


# --- Settings -------------------------------------------------------------

def get_settings():
    res = db().table("app_settings").select("*").eq("id", 1).limit(1).execute()
    return (res.data or [{}])[0]


def save_settings(patch):
    db().table("app_settings").update(patch).eq("id", 1).execute()
