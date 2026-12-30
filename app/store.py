"""Local storage API. All reads and writes go to the same on-disk store."""

from app import store_local

_PUBLIC = [
    "all_ats_companies", "get_ats_companies", "has_ats_companies", "upsert_ats_companies", "set_board_enabled",
    "get_company_by_name", "get_company", "upsert_company",
    "set_company_state", "companies_by_state", "reserve_contact_retries", "list_companies",
    "existing_job_uids", "insert_jobs", "get_job", "latest_job_for_company",
    "get_contact", "insert_contacts", "update_contact", "delete_contact",
    "contacts_for_company", "contacts_without_drafts",
    "insert_draft", "get_draft", "update_draft", "update_draft_if_status",
    "approve_drafts", "claim_draft_for_send", "draft_queue",
    "all_companies", "all_contacts", "all_jobs", "all_drafts",
    "all_job_descriptions", "count_drafts_by_status", "count_drafts_by_track",
    "company_tracks", "sent_today_count", "used_today_count",
    "start_run", "finish_run", "recent_runs",
    "get_settings", "save_settings", "review_version", "approve_reviewed",
    "sender_accounts", "change_sender", "mailbox",
    "save_schedule", "reserve_search",
    "delivery_lock", "delivery_allowed", "resolve_delivery", "DailyCapReached", "manual_jobs",
    "insert_pending_draft", "ensure_companies", "latest_jobs",
]


for _name in _PUBLIC:
    globals()[_name] = getattr(store_local, _name)

_now = store_local._now


def backend_label():
    return "local files (data/db)"
