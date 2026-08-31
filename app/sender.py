"""Sends approved drafts. The only place in the app that actually emails.

Two independent caps guard this:
  * app_settings.daily_send_cap  -- editable from the dashboard
  * config.MAX_SENDS_PER_RUN     -- env-level hard ceiling per batch

A draft only becomes sendable once you approve it in the review queue, so
this never touches anything DeepSeek generated but you haven't seen.

Batch sends are PACED: a randomized 20-45s gap between emails, because a
burst of identical-pattern cold emails in the same second is exactly what
trips Gmail's spam heuristics. That pacing is why send_approved_batch is a
slow call -- run it via the background endpoint, not inline in a request.
"""

import random
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from app import config, store, gmail_client, profiles

# Randomized delay between batch sends (seconds). Bursts hurt deliverability.
SEND_GAP_RANGE = (20, 45)

# One batch at a time -- two overlapping batches could each read
# sent_today_count before the other's sends land and overshoot the cap.
_batch_lock = threading.Lock()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _resume_attachment(draft):
    """(file_path, display_name) for the resume matching this draft's job
    track, or None if the file isn't on disk. The recipient always sees a
    clean 'Hemant_Yadav_Resume.pdf' -- never the internal track-named file,
    which would reveal the resume is one of several targeted variants."""
    track = "dev"
    if draft.get("job_id"):
        job = store.get_job(draft["job_id"])
        track = (job or {}).get("role_category") or "dev"
    rel = profiles.RESUME_FILES.get(track) or profiles.RESUME_FILES["dev"]
    path = Path(config.ROOT) / rel
    if not path.exists():
        return None
    display = f"{profiles.NAME.replace(' ', '_')}_Resume.pdf"
    return str(path), display


def send_single(draft_id):
    """Single send from the dashboard. Honours the daily cap so the per-draft
    Send button can't be used to blow past the limit the batch send respects.
    Returns (ok, detail)."""
    settings = store.get_settings()
    daily_cap = int(settings.get("daily_send_cap") or 25)
    already_sent = store.sent_today_count()
    if already_sent >= daily_cap:
        return False, (f"daily cap reached ({already_sent}/{daily_cap} sent today). "
                       f"Raise it in Settings to send more.")
    return send_draft(draft_id)


def send_draft(draft_id):
    """Sends one approved draft. Returns (ok, detail).

    Claims the draft atomically (approved -> sending) before doing any work, so
    two concurrent send requests can't email the same person twice."""
    draft = store.get_draft(draft_id)
    if not draft:
        return False, "draft not found"
    if draft["status"] == "sent":
        return False, "already sent"
    if draft["status"] != "approved":
        return False, f"draft is '{draft['status']}', must be approved first"

    claimed = store.claim_draft_for_send(draft_id)
    if not claimed:
        current = store.get_draft(draft_id)
        return False, (f"draft is '{(current or {}).get('status', '?')}', "
                       f"not available to send (already claimed or sent)")
    draft = claimed

    res = (store.db().table("contacts").select("*")
           .eq("id", draft["contact_id"]).limit(1).execute())
    contact = (res.data or [None])[0]
    if not contact or not (contact.get("email") or "").strip():
        store.update_draft(draft_id, {"status": "failed",
                                      "error": "contact has no email"})
        return False, "contact has no email"

    attachment = _resume_attachment(draft)
    try:
        message_id = gmail_client.send_email(
            to=contact["email"],
            subject=draft["subject"],
            body=draft["body"],
            attachments=[attachment] if attachment else None,
        )
    except Exception as e:
        store.update_draft(draft_id, {"status": "failed", "error": str(e)[:500]})
        return False, str(e)

    store.update_draft(draft_id, {
        "status": "sent",
        "sent_at": _now(),
        "gmail_message_id": message_id,
        "error": None,
    })
    store.set_company_state(draft["company_id"], "contacted")
    return True, message_id


def send_approved_batch(limit=None, log=None):
    """Sends every approved draft, up to the smaller of the dashboard cap,
    the env ceiling, and any explicit limit passed in -- with a randomized
    pause between sends (see SEND_GAP_RANGE). Returns a summary dict.

    Slow by design; call it from a background thread (app/main.py does)."""
    _log = log or (lambda m: None)
    if not _batch_lock.acquire(blocking=False):
        return {"sent": 0, "failed": 0, "skipped_cap": False,
                "detail": "a batch send is already running"}
    try:
        settings = store.get_settings()
        daily_cap = int(settings.get("daily_send_cap") or 25)
        already_sent = store.sent_today_count()
        remaining_today = max(0, daily_cap - already_sent)

        ceiling = min(remaining_today, config.MAX_SENDS_PER_RUN)
        if limit is not None:
            ceiling = min(ceiling, int(limit))

        if ceiling <= 0:
            return {"sent": 0, "failed": 0, "skipped_cap": True,
                    "detail": f"daily cap reached ({already_sent}/{daily_cap} sent today)"}

        approved = store.draft_queue(status="approved", limit=ceiling)
        sent = failed = 0
        errors = []
        for n, row in enumerate(approved[:ceiling]):
            if n:  # pause between sends, not before the first
                time.sleep(random.uniform(*SEND_GAP_RANGE))
            ok, detail = send_draft(row["draft_id"])
            if ok:
                sent += 1
                _log(f"  sent -> {row.get('contact_email')}")
            else:
                failed += 1
                errors.append(f"{row.get('contact_email')}: {detail}")
                _log(f"  ! failed -> {row.get('contact_email')}: {detail}")

        return {"sent": sent, "failed": failed, "skipped_cap": False,
                "errors": errors[:10],
                "detail": f"{sent} sent, {failed} failed "
                          f"({already_sent + sent}/{daily_cap} today)"}
    finally:
        _batch_lock.release()
