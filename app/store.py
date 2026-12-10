"""Storage facade. Picks Supabase or local JSON files at call time (see
config.storage_backend), so the rest of the app just calls store.<name>."""

from app import config, store_local, store_supabase

_PUBLIC = [
    "get_ats_companies", "has_ats_companies", "upsert_ats_companies",
    "get_company_by_name", "get_company", "upsert_company",
    "set_company_state", "companies_by_state", "list_companies",
    "existing_job_uids", "insert_jobs", "get_job", "latest_job_for_company",
    "get_contact", "insert_contacts", "update_contact", "delete_contact",
    "contacts_for_company", "contacts_without_drafts",
    "insert_draft", "get_draft", "update_draft", "update_draft_if_status",
    "approve_drafts", "claim_draft_for_send", "draft_queue",
    "all_companies", "all_contacts", "all_jobs", "all_drafts",
    "all_job_descriptions", "count_drafts_by_status", "count_drafts_by_track",
    "company_tracks", "sent_today_count",
    "start_run", "finish_run", "recent_runs",
    "get_settings", "save_settings", "runs_started_today",
    "create_user", "get_user", "get_user_by_email", "list_users",
    "count_users", "update_user",
    "create_invite", "get_invite_by_hash", "list_invites", "claim_invite",
    "update_invite", "delete_invite",
]


def _backend():
    return store_supabase if config.storage_backend() == "supabase" else store_local


def _delegate(name):
    def call(*args, **kwargs):
        return getattr(_backend(), name)(*args, **kwargs)
    call.__name__ = name
    call.__qualname__ = name
    return call


for _name in _PUBLIC:
    globals()[_name] = _delegate(_name)


def _now():
    return _backend()._now()


def backend_label():
    """For the page footer. Never raises: the footer also renders on the
    'Configuration missing' page, which is where a half-set config lands."""
    try:
        backend = config.storage_backend()
    except RuntimeError:
        return "misconfigured (see error)"
    return "Supabase" if backend == "supabase" else "local files (data/db)"
