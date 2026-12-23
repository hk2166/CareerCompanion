"""Sends approved drafts. The only place in the app that actually emails.

Two independent caps guard this:
  * app_settings.daily_send_cap  -- editable from the dashboard
  * config.MAX_SENDS_PER_RUN     -- env-level hard ceiling per batch

A draft only becomes sendable once you approve it in the review queue, so
this never touches anything DeepSeek generated but you haven't seen. The
recipient address is checked right before Gmail (app/mailcheck.py); a dead
one is marked 'undeliverable' instead of bouncing.

Batch sends are PACED: a randomized 20-45s gap between emails, because a
burst of identical-pattern cold emails in the same second is exactly what
trips Gmail's spam heuristics. That pacing is why send_approved_batch is a
slow call -- run it via the background endpoint, not inline in a request.
"""

import random
import re
import threading
import time
from datetime import datetime, timezone

from app import (config, drafter, guard, store, gmail_client, mailcheck,
                 profiles, resume)

# Randomized delay between batch sends (seconds). Bursts hurt deliverability.
SEND_GAP_RANGE = (20, 45)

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


def send_single(draft_id):
    """Single send from the dashboard. Honours the daily cap so the per-draft
    Send button can't be used to blow past the limit the batch send respects.
    Returns (ok, detail)."""
    settings = store.get_settings()
    daily_cap = int(settings.get("daily_send_cap", 15))
    already_sent = store.sent_today_count()
    if already_sent >= daily_cap:
        return False, (f"daily cap reached ({already_sent}/{daily_cap} sent today). "
                       f"Raise it in Settings to send more.")
    return send_draft(draft_id)


def send_draft(draft_id):
    """Serialize just this draft until the delivery result is persisted."""
    with store.delivery_lock(draft_id) as acquired:
        if not acquired:
            return False, "This draft is already being sent."
        return _send_locked(draft_id)


def _send_locked(draft_id):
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
        claimed = store.claim_draft_for_send(draft_id)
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

    if not store.delivery_allowed(draft_id):
        return False, "Daily cap reached or the draft is no longer available."
    try:
        message_id = gmail_client.send_email(
            to=contact["email"],
            subject=draft["subject"],
            body=draft["body"],
            attachments=[attachment] if attachment else None,
        )
    except gmail_client.DailyLimitReached:
        store.update_draft(draft_id, {"status": "approved"})
        return False, DAILY_LIMIT_DETAIL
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


def send_approved_batch(limit=None, log=None):
    """Sends every approved draft, up to the smaller of the dashboard cap,
    the env ceiling, and any explicit limit passed in -- with a randomized
    pause between sends (see SEND_GAP_RANGE). Returns a summary dict.

    Slow by design; call it from a background thread (app/main.py does)."""
    _log = log or (lambda m: None)
    lock = _batch_lock
    if not lock.acquire(blocking=False):
        return {"sent": 0, "failed": 0, "skipped_cap": False,
                "detail": "a batch send is already running"}
    try:
        settings = store.get_settings()
        daily_cap = int(settings.get("daily_send_cap", 15))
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
        limit_hit = no_resume = False
        errors = []
        stopped = ""
        for n, row in enumerate(approved[:ceiling]):
            if n:  # pause between sends, not before the first
                time.sleep(random.uniform(*SEND_GAP_RANGE))
            ok, detail = send_draft(row["draft_id"])
            if ok:
                sent += 1
                _log(f"  sent -> {row.get('contact_email')}")
            elif detail.startswith(("Daily cap reached", "Delivery uncertain")):
                stopped = detail
                _log(detail)
                break
            elif detail == DAILY_LIMIT_DETAIL:
                _log(f"  ! {detail}")
                limit_hit = True
                break
            elif detail == NO_RESUME_DETAIL:
                _log(f"  ! {detail}")
                no_resume = True
                break
            else:
                failed += 1
                errors.append(f"{row.get('contact_email')}: {detail}")
                _log(f"  ! failed -> {row.get('contact_email')}: {detail}")

        return {"sent": sent, "failed": failed, "skipped_cap": stopped.startswith("Daily cap"),
                "errors": errors[:10],
                "detail": f"{sent} sent, {failed} failed "
                          f"({already_sent + sent}/{daily_cap} today)"
                          + (f". {stopped}" if stopped else "")
                          + (f". {DAILY_LIMIT_DETAIL}" if limit_hit else "")
                          + (f". Stopped: {NO_RESUME_DETAIL}" if no_resume else "")}
    finally:
        lock.release()
