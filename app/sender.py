"""Sends approved drafts. The only place in the app that actually emails.

Two independent caps guard this:
  * app_settings.daily_send_cap  -- editable from the dashboard
  * config.MAX_SENDS_PER_RUN     -- env-level hard ceiling per batch

A draft only becomes sendable once you approve it in the review queue, so
this never touches anything DeepSeek generated but you haven't seen.
"""

from datetime import datetime, timezone

from app import config, store, gmail_client


def _now():
    return datetime.now(timezone.utc).isoformat()


def send_draft(draft_id):
    """Sends one approved draft. Returns (ok, detail)."""
    draft = store.get_draft(draft_id)
    if not draft:
        return False, "draft not found"
    if draft["status"] == "sent":
        return False, "already sent"
    if draft["status"] != "approved":
        return False, f"draft is '{draft['status']}', must be approved first"

    res = (store.db().table("contacts").select("*")
           .eq("id", draft["contact_id"]).limit(1).execute())
    contact = (res.data or [None])[0]
    if not contact or not (contact.get("email") or "").strip():
        store.update_draft(draft_id, {"status": "failed",
                                      "error": "contact has no email"})
        return False, "contact has no email"

    try:
        message_id = gmail_client.send_email(
            to=contact["email"],
            subject=draft["subject"],
            body=draft["body"],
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


def send_approved_batch(limit=None):
    """Sends every approved draft, up to the smaller of the dashboard cap,
    the env ceiling, and any explicit limit passed in.
    Returns a summary dict."""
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
    for row in approved[:ceiling]:
        ok, detail = send_draft(row["draft_id"])
        if ok:
            sent += 1
        else:
            failed += 1
            errors.append(f"{row.get('contact_email')}: {detail}")

    return {"sent": sent, "failed": failed, "skipped_cap": False,
            "errors": errors[:10],
            "detail": f"{sent} sent, {failed} failed "
                      f"({already_sent + sent}/{daily_cap} today)"}
