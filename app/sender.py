"""Sends approved drafts. The only place in the app that actually emails.

The daily allowance includes individual sends and reservations. A batch
takes a snapshot of approved drafts, bounded by the confirmed count and
the saved batch limit. Reducing either cap can stop an active batch.
"""

import random
import re
import threading
import time
from datetime import datetime, timezone

from app import (config, drafter, guard, store, gmail_client, mailcheck,
                 profiles, resume)

BATCH_STOP = "Batch limit reduced. Remaining drafts stay approved."

NO_RESUME_DETAIL = ("no resume to attach: upload your CV in Settings "
                    "or save one on the Resume page")

DAILY_LIMIT_DETAIL = ("Gmail's daily sending limit reached -- the rest stay "
                      "approved; try again tomorrow")

# The batch lock avoids duplicate workers. The store enforces the cap across
# individual sends, batches and processes, including unconfirmed deliveries.
_batch_lock = threading.Lock()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _job(draft):
    return store.get_job(draft["job_id"]) if draft.get("job_id") else None


def attachment_stem(data=None):
    """Safe file-name stem for the candidate: the profile or Settings name,
    else the saved resume's own name, else 'My'."""
    name = (profiles.candidate_name()
            or profiles.candidate_name(store.get_settings())
            or ((data or {}).get("name") or "").strip())
    return re.sub(r"\W+", "_", name).strip("_") or "My"


def _resume_attachment(draft):
    """(pdf_bytes, display_name) for the resume matching this draft's job
    track, rendered fresh from the Resume page (or its seed until something
    is saved there). Only generated PDFs omit the phone field.
    The recipient sees a clean 'Your_Name_Resume.pdf' -- never a
    track-named file, which would reveal the resume is one of several
    targeted variants."""
    track = (_job(draft) or {}).get("role_category") or "dev"
    data, source = resume.load()
    if source == "template":
        # A recipient's copy: send the CV they uploaded, if any.
        cv = profiles.uploaded_cv()
        if not cv:
            return None
        raw = cv.read_bytes()
        if not raw:
            return None
        return raw, f"{attachment_stem()}_Resume{cv.suffix}"
    display = f"{attachment_stem(data)}_Resume.pdf"
    return resume.render_track_pdf(track, {**data, "phone": ""}), display


def outgoing_problems(draft):
    """Last check before Gmail: invented profile links or the phone number.
    Re-run at send time because drafts can be edited by hand, and drafts
    written before this check existed are still in the queue."""
    known_urls, phone = drafter.outgoing_rules(_job(draft))
    return guard.outgoing_problems(
        f"{draft.get('subject') or ''}\n{draft.get('body') or ''}",
        known_urls=known_urls, phone=phone)


def send_single(draft_id, account_id=None):
    """Single send from the dashboard. Honours the daily cap so the per-draft
    Send button can't be used to blow past the limit the batch send respects.
    Returns (ok, detail)."""
    settings = store.get_settings()
    daily_cap = int(settings.get("daily_send_cap", 500))
    already_sent = store.sent_today_count()
    if already_sent >= daily_cap:
        return False, (f"daily cap reached ({already_sent}/{daily_cap} sent today). "
                       f"Raise it in Settings to send more.")
    return send_draft(draft_id, sender_ids=[account_id] if account_id else None)


def send_draft(draft_id, *, batch_position=None, sender_ids=None):
    """Serialize just this draft until the delivery result is persisted."""
    with store.delivery_lock(draft_id) as acquired:
        if not acquired:
            return False, "This draft is already being sent."
        return _send_locked(draft_id, batch_position, sender_ids)


def _send_locked(draft_id, batch_position, sender_ids):
    draft = store.get_draft(draft_id)
    if not draft:
        return False, "draft not found"
    if draft["status"] == "sent":
        return False, "already sent"
    if draft["status"] != "approved":
        return False, f"draft is '{draft['status']}', must be approved first"

    problems = outgoing_problems(draft)
    if problems:
        # Back to review with the reason on it -- fix the text, re-approve.
        store.update_draft_if_status(draft_id, {
            "status": "pending_review",
            "error": ("[blocked before send] " + " | ".join(problems))[:500],
        }, ["approved"])
        return False, "blocked before send: " + "; ".join(problems)

    try:
        claimed = (store.claim_draft_for_send(draft_id) if sender_ids is None
                   else store.claim_draft_for_send(draft_id, sender_ids))
    except store.DailyCapReached as exc:
        return False, str(exc)
    if not claimed:
        current = store.get_draft(draft_id)
        return False, (f"draft is '{(current or {}).get('status', '?')}', "
                       f"not available to send (already claimed or sent)")
    if any(draft.get(k) != claimed.get(k) for k in ("subject", "body", "contact_id", "job_id")):
        store.update_draft(draft_id, {"status": "pending_review", "error": "Draft changed. Review again."})
        return False, "Draft changed. Review again."
    draft = claimed

    try:
        contact = store.get_contact(draft["contact_id"])
        attachment = _resume_attachment(draft)
    except Exception as e:
        # Nothing was emailed -- release the claim so the draft isn't stuck
        # in the sending state.
        store.update_draft(draft_id, {"status": "approved"})
        return False, f"couldn't prepare send: {e}"
    if attachment is None:
        store.update_draft(draft_id, {"status": "approved"})
        return False, NO_RESUME_DETAIL
    if not contact or not (contact.get("email") or "").strip():
        store.update_draft(draft_id, {"status": "failed",
                                      "error": "contact has no email"})
        return False, "contact has no email"

    # Re-checked at send time, not just when the contact was found: mailboxes
    # close, and older contacts were never checked. A bounce costs reputation.
    email = contact["email"].strip()
    try:
        chk = mailcheck.check(email)
        reason = mailcheck.problem(chk, guessed=contact.get("email_source") == "guessed")
    except Exception:
        store.update_draft(draft_id, {"status": "approved"})
        return False, "Address validation failed. Left approved to try again."
    if chk["result"] not in ("valid", "invalid", "risky"):
        store.update_draft(draft_id, {"status": "approved"})
        return False, (f"couldn't check {email} right now ({chk.get('message', 'unknown')}); "
                       f"left approved to try again")
    if reason:
        store.update_draft(draft_id, {"status": "undeliverable",
                                      "error": f"[not sent] {email}: {reason}"[:500]})
        return False, f"not sent, {reason}"

    if batch_position is not None and batch_position > _batch_cap(store.get_settings()):
        store.update_draft(draft_id, {"status": "approved"})
        return False, BATCH_STOP
    if not store.delivery_allowed(draft_id):
        return False, "Daily cap reached or the draft is no longer available."
    try:
        message_id = gmail_client.send_email(
            account_id=draft.get("sender_id"),
            to=contact["email"],
            subject=draft["subject"],
            body=draft["body"],
            attachments=[attachment] if attachment else None,
        )
    except gmail_client.DailyLimitReached:
        store.update_draft(draft_id, {"status": "approved"})
        return False, DAILY_LIMIT_DETAIL
    except gmail_client.SenderUnavailable as e:
        store.update_draft(draft_id, {"status": "approved"})
        return False, f"Sender unavailable. {e}"
    except gmail_client.DeliveryRejected as e:
        store.update_draft(draft_id, {"status": "failed", "error": str(e)[:500]})
        return False, str(e)
    except Exception:
        # The transport may have accepted the message before disconnecting.
        detail = "Delivery uncertain. Check Gmail Sent before resolving this draft."
        store.update_draft(draft_id, {"status": "uncertain", "error": detail})
        return False, detail

    store.update_draft(draft_id, {
        "status": "sent",
        "sent_at": _now(),
        "gmail_message_id": message_id,
        "error": None,
    })
    store.set_company_state(draft["company_id"], "contacted")
    return True, message_id


def _batch_cap(settings):
    return settings.get("max_sends_per_run", config.MAX_SENDS_PER_RUN)


def batch_plan(settings, approved, limit=None, sender_ids=None):
    """Shared preview and execution budget. The store rechecks every claim."""
    batch = _batch_cap(settings)
    daily = settings["daily_send_cap"]
    used = store.used_today_count()
    remaining = max(0, daily - used)
    accounts = store.sender_accounts()
    selected = [a for a in accounts if a["remaining"] and
                (sender_ids is None or a["id"] in sender_ids)]
    capacity = sum(a["remaining"] for a in selected)
    constrained = bool(accounts) or sender_ids is not None
    if constrained:
        remaining = min(remaining, capacity)
    count = min(approved, remaining, batch)
    if limit is not None:
        count = min(count, max(0, limit))
    if not daily:
        reason = "Sending paused. The daily cap is zero."
    elif constrained and not capacity:
        reason = "No enabled sender has capacity. Check accounts in Settings."
    elif not remaining:
        reason = "Daily cap reached. All slots are used or reserved."
    elif not batch:
        reason = "Batch sending paused. The batch limit is zero."
    elif count == approved:
        reason = ""
    elif count == remaining:
        reason = "Limited by today's remaining allowance."
    elif count == batch:
        reason = "Limited by the batch size in Settings."
    else:
        reason = "Limited to the count confirmed on the review page."
    return {"count": count, "approved": approved, "remaining": remaining, "used": used,
            "accounts": accounts, "selected": selected, "capacity": capacity, "reason": reason}


def _wait_between_attempts(settings, position):
    """Break long waits into short intervals so a pause takes effect promptly."""
    seconds = random.randint(settings["send_gap_min"], settings["send_gap_max"])
    while seconds > 0:
        interval = min(seconds, 5)
        time.sleep(interval)
        seconds -= interval
        current = store.get_settings()
        if position > _batch_cap(current):
            return BATCH_STOP
        if not current["daily_send_cap"]:
            return "Daily cap reached. Sending paused."
    return ""


def send_approved_batch(limit=None, log=None, progress=None, sender_ids=None):
    """Attempt at most one batch. Never expand a batch after confirmation."""
    _log = log or (lambda m: None)
    if not _batch_lock.acquire(blocking=False):
        return {"sent": 0, "failed": 0, "skipped_cap": False,
                "detail": "a batch send is already running"}
    try:
        settings = {**config.limit_defaults(), **store.get_settings()}
        total = store.count_drafts_by_status().get("approved", 0)
        plan = batch_plan(settings, total, limit, sender_ids)
        if not plan["count"]:
            return {"sent": 0, "failed": 0, "skipped_cap": bool(plan["reason"]),
                    "detail": plan["reason"] or "No approved drafts to send."}

        approved = store.draft_queue(status="approved", limit=plan["count"])
        rotation = [a["id"] for a in plan["selected"]]
        sent = failed = 0
        errors = []
        stopped = ""
        if progress:
            progress(len(approved), 0, 0)
        for position, row in enumerate(approved, 1):
            if position > 1:
                current = {**settings, **store.get_settings()}
                if position > _batch_cap(current):
                    stopped = BATCH_STOP
                    break
                stopped = _wait_between_attempts(current, position)
                if stopped:
                    break
            ok, detail = send_draft(row["draft_id"], batch_position=position,
                                    sender_ids=rotation or None)
            if rotation:
                # Advance past the actual sender, including when a full or paused
                # account had to be skipped during the atomic reservation.
                actual = (store.get_draft(row["draft_id"]) or {}).get("sender_id")
                next_index = rotation.index(actual) + 1 if actual in rotation else 1
                rotation = rotation[next_index:] + rotation[:next_index]
            if ok:
                sent += 1
                _log(f"  sent -> {row.get('contact_email')}")
            elif (detail.startswith(("Daily cap reached", "Delivery uncertain", "Sender unavailable"))
                  or detail in (DAILY_LIMIT_DETAIL, NO_RESUME_DETAIL, BATCH_STOP)):
                stopped = detail
                _log(detail)
                break
            else:
                failed += 1
                errors.append(f"{row.get('contact_email')}: {detail}")
                _log(f"  ! failed -> {errors[-1]}")
            if progress:
                progress(len(approved), sent, failed)

        left = store.count_drafts_by_status().get("approved", 0)
        reason = stopped or plan["reason"]
        daily = store.get_settings()["daily_send_cap"]
        detail = (f"{sent} sent, {failed} failed. {store.sent_today_count()}/{daily} today. "
                  f"{left} still approved. {reason}").strip()
        return {"sent": sent, "failed": failed, "remaining": left,
                "skipped_cap": stopped.startswith("Daily cap") or stopped == BATCH_STOP,
                "errors": errors[:10], "detail": detail}
    finally:
        _batch_lock.release()
