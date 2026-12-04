"""FastAPI app: JSON API + server-rendered dashboard, one service.

There is no login. This app can send email as you, so keep it bound to
127.0.0.1 (start.sh does) rather than exposing it on a public URL.
"""

import asyncio
import importlib.util
import threading
import traceback
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx
from fastapi import FastAPI, Request, Form, File, UploadFile, HTTPException
from fastapi.responses import (HTMLResponse, RedirectResponse, JSONResponse, Response,
                               FileResponse)
from fastapi.templating import Jinja2Templates
from postgrest.exceptions import APIError

from app import (config, store, sender, gmail_client, cv_parser, profiles, llm,
                 resume, export)
from app.pipeline import run_pipeline
from app import linkedin_outreach as outreach
from scraper import linkedin_browser as lb
from scraper import linkedin_scraper as linkedin

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="Job Outreach Pipeline")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.globals["storage_label"] = store.backend_label


def _wants_html(request: Request):
    """Page loads and form posts ask for text/html. The resume editor's
    fetch() calls don't -- they need JSON whose `error` they can show."""
    return "text/html" in request.headers.get("accept", "")


@app.exception_handler(RuntimeError)
def config_error_handler(request: Request, exc: RuntimeError):
    """Missing config is the most likely first-run failure. Show what's
    missing instead of a stack trace."""
    if not _wants_html(request):
        return JSONResponse({"error": str(exc)}, status_code=503)
    return templates.TemplateResponse(
        request, "needs_setup.html", {"detail": str(exc)}, status_code=503)


@app.exception_handler(APIError)
def db_error_handler(request: Request, exc: APIError):
    """Two first-run states of a Supabase project would otherwise be a 500 on
    every page: no tables yet (PGRST205), and tables the app's key can't read
    (42501: newer projects don't grant API roles access to tables made in
    SQL). supabase_schema.sql fixes both. Other database errors keep the 500."""
    if exc.code == "PGRST205":
        title, intro = ("Create the tables", "The app reached your Supabase "
                        "project, but its tables don't exist yet.")
    elif exc.code == "42501":
        title, intro = ("Give the app access to its tables", "The app reached "
                        "your Supabase project, but its key isn't allowed to "
                        "use the tables.")
    else:
        raise exc
    host = urlparse(config.SUPABASE_URL).hostname or ""
    ref = host.split(".")[0] if host.endswith(".supabase.co") else ""
    sql_url = (f"https://supabase.com/dashboard/project/{ref}/sql/new" if ref
               else "https://supabase.com/dashboard/projects")
    if not _wants_html(request):
        return JSONResponse({"error": f"{intro} Run supabase_schema.sql in "
                             f"{sql_url}"}, status_code=503)
    return templates.TemplateResponse(request, "needs_setup.html", {
        "title": title,
        "intro": intro,
        "detail": exc.message,
        "no_tables": True,
        "sql_url": sql_url,
    }, status_code=503)


@app.exception_handler(httpx.TransportError)
def db_unreachable_handler(request: Request, exc: httpx.TransportError):
    """Every page reads Supabase, so an unreachable project (paused, deleted,
    or offline) would otherwise be a bare 500 on every page."""
    host = urlparse(config.SUPABASE_URL).hostname or config.SUPABASE_URL
    if not _wants_html(request):
        return JSONResponse({"error": f"Can't reach Supabase ({host}: {exc})"},
                            status_code=503)
    return templates.TemplateResponse(request, "needs_setup.html", {
        "title": "Can't reach Supabase",
        "detail": f"{host}: {exc}",
        "unreachable": True,
    }, status_code=503)

# In-process state for the background run. Single worker by design -- see
# render.yaml, which pins --workers 1 so this stays truthful.
_run_state = {"running": False, "log": [], "summary": None, "error": None}
_run_lock = threading.Lock()

# Same pattern for the paced batch send (20-45s between emails means a full
# batch takes many minutes -- it must not run inside a request).
_send_state = {"running": False, "log": [], "summary": None}

# LinkedIn connect / scrape. One at a time: Chromium locks its profile folder.
_li_state = {"running": False, "action": None, "log": [], "error": None}
_li_stop = threading.Event()


# ── Dashboard ─────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    counts = store.count_drafts_by_status()
    settings = store.get_settings()
    gmail_ok, gmail_detail = (False, "not configured")
    if gmail_client.method():
        gmail_ok, gmail_detail = gmail_client.check_connection()

    return templates.TemplateResponse(request, "dashboard.html", {"counts": counts,
        "li": _li_counts(linkedin.load_rows(), outreach.load_queue()),
        "li_connected": lb.session_status()["connected"],
        "pending": counts.get("pending_review", 0),
        "approved": counts.get("approved", 0),
        "sent": counts.get("sent", 0),
        "failed": counts.get("failed", 0),
        "bad_address": counts.get("undeliverable", 0) + counts.get("bounced", 0),
        "sent_today": store.sent_today_count(),
        "daily_cap": settings.get("daily_send_cap", 25),
        "runs": store.recent_runs(5),
        "run_state": _run_state,
        "gmail_ok": gmail_ok,
        "gmail_detail": gmail_detail,
        "profile_set": profiles.has_profile(settings),
        "model": llm.active_model(),
    })


@app.get("/drafts", response_class=HTMLResponse)
def drafts_page(request: Request, status_filter: str = "pending_review",
                track: str = "all", approved: int | None = None):
    rows = store.draft_queue(
        status=None if status_filter == "all" else status_filter,
        track=None if track == "all" else track,
        limit=500)  # high enough that "Approve all" covers the whole tab
    return templates.TemplateResponse(request, "drafts.html", {
        "drafts": rows,
        "status_filter": status_filter,
        "track": track,
        "counts": store.count_drafts_by_status(),
        "track_counts": store.count_drafts_by_track(),
        "track_labels": profiles.TRACK_LABELS,
        "attachment_label": profiles.attachment_label(),
        "bulk_approved": approved,
    })


@app.get("/companies", response_class=HTMLResponse)
def companies_page(request: Request, track: str = "all"):
    companies = store.list_companies(300)
    tracks_map = store.company_tracks([c["id"] for c in companies])
    for c in companies:
        c["tracks"] = tracks_map.get(c["id"], [])
    if track != "all":
        companies = [c for c in companies if track in c["tracks"]]
    return templates.TemplateResponse(request, "companies.html", {
        "companies": companies,
        "track": track,
        "track_labels": profiles.TRACK_LABELS,
    })


@app.get("/export/csv")
def export_csv(request: Request):
    csv_text, filename = export.build_csv()
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


templates.env.globals["owner_profile"] = lambda: (config.PROFILE_DIR / "profile.json").exists()


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: int = 0):
    return templates.TemplateResponse(request, "settings.html", {"s": store.get_settings(), "saved": bool(saved),
    })


@app.post("/settings")
def save_settings(request: Request,
                  sender_name: str = Form(""),
                  sender_headline: str = Form(""),
                  resume_summary: str = Form(""),
                  tone_instructions: str = Form(""),
                  daily_send_cap: int = Form(25)):
    store.save_settings({
        "sender_name": sender_name.strip(),
        "sender_headline": sender_headline.strip(),
        "resume_summary": resume_summary.strip(),
        "tone_instructions": tone_instructions.strip(),
        "daily_send_cap": max(0, int(daily_send_cap)),
    })
    return RedirectResponse("/settings?saved=1", status_code=303)


@app.post("/settings/upload-cv")
async def upload_cv(request: Request, cv_file: UploadFile = File(...)):
    current = store.get_settings()

    try:
        raw_bytes = await cv_file.read()
        profiles.save_uploaded_cv(raw_bytes, cv_file.filename)
        profile = cv_parser.profile_from_upload(raw_bytes, cv_file.filename)
    except Exception as e:
        return templates.TemplateResponse(request, "settings.html", {
            "s": current, "saved": False, "cv_error": str(e),
        }, status_code=400)

    # Pre-fill the form with what was extracted but do NOT save yet -- same
    # review-before-commit pattern as the draft queue. Nothing is persisted
    # until you actually click Save below.
    preview = {
        **current,
        "sender_name": profile.name,
        "sender_headline": profile.headline,
        "resume_summary": profile.resume_summary,
    }
    return templates.TemplateResponse(request, "settings.html", {
        "s": preview, "saved": False,
        "cv_notice": f"Extracted from {cv_file.filename}. Review the fields below, "
                     f"edit anything that's off, then click Save to keep it. "
                     f"Your CV file is kept and attached to your emails.",
    })


# ── Resume editor ─────────────────────────────────────────────────────────

@app.get("/resume", response_class=HTMLResponse)
def resume_page(request: Request):
    data, source = resume.load()
    return templates.TemplateResponse(request, "resume.html", {
        "data": data, "source": source,
        "tracks": resume.TRACKS, "track_labels": profiles.TRACK_LABELS,
    })


def _pdf_response(pdf, filename, download=False):
    disposition = "attachment" if download else "inline"
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'{disposition}; filename="{filename}"',
        "Cache-Control": "no-store",
    })


@app.post("/resume/preview")
async def resume_preview(request: Request, track: str = "dev"):
    """Renders the unsaved editor state -- this is the live preview."""
    try:
        data = resume.normalize(await request.json())
        pdf = resume.render_track_pdf(track, data)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    return _pdf_response(pdf, "preview.pdf")


@app.post("/resume/save")
async def resume_save(request: Request):
    try:
        data = resume.save(await request.json())
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except OSError as e:
        return JSONResponse({"error": f"couldn't write the resume file: {e}"},
                            status_code=500)
    return JSONResponse({"ok": True, "data": data})


@app.post("/resume/undo-save")
def resume_undo_save(request: Request):
    """Restores the version before the last save (one level of undo)."""
    previous = resume.load_previous()
    if not previous:
        return JSONResponse({"error": "no earlier saved version"}, status_code=404)
    return JSONResponse({"ok": True, "data": resume.save(previous)})


@app.get("/resume/{track}.pdf")
def resume_download(request: Request, track: str):
    """The saved resume for one track -- exactly what gets attached."""
    if track not in resume.TRACKS:
        raise HTTPException(status_code=404)
    data, _ = resume.load()
    name = f"{sender.attachment_stem(data)}_Resume_{track}.pdf"
    return _pdf_response(resume.render_track_pdf(track), name, download=True)


# ── Draft actions ─────────────────────────────────────────────────────────

@app.post("/drafts/{draft_id}/approve")
def approve_draft(request: Request, draft_id: int,
                  subject: str = Form(None), body: str = Form(None)):
    patch = {"status": "approved", "reviewed_at": store._now()}
    # Let the reviewer edit DeepSeek's text before approving.
    if subject is not None:
        patch["subject"] = subject.strip()
    if body is not None:
        patch["body"] = body.strip()
    # Only a draft still awaiting review can be approved -- re-approving a
    # sent or in-flight draft would queue a second email to the same person.
    store.update_draft_if_status(draft_id, patch, ["pending_review"])
    return RedirectResponse("/drafts", status_code=303)


@app.post("/drafts/approve-all")
def approve_all_drafts(request: Request, draft_ids: list[int] = Form([]),
                       track: str = Form("all")):
    """Approves exactly the drafts the page listed (it posts their ids), so a
    draft created after the page loaded is never approved unseen."""
    n = store.approve_drafts(draft_ids)
    return RedirectResponse(
        f"/drafts?status_filter=pending_review&track={quote(track)}&approved={n}",
        status_code=303)


@app.post("/drafts/{draft_id}/reject")
def reject_draft(request: Request, draft_id: int):
    store.update_draft_if_status(draft_id, {"status": "rejected",
                                            "reviewed_at": store._now()},
                                 ["pending_review", "approved"])
    return RedirectResponse("/drafts", status_code=303)


@app.post("/drafts/{draft_id}/send")
def send_one(request: Request, draft_id: int):
    sender.send_single(draft_id)
    # Land on whichever tab the draft ended up in (sent, still approved,
    # or undeliverable), where its reason is shown.
    status = (store.get_draft(draft_id) or {}).get("status") or "approved"
    return RedirectResponse(f"/drafts?status_filter={status}", status_code=303)


def _background_send():
    try:
        summary = sender.send_approved_batch(
            log=lambda m: _send_state["log"].append(str(m)))
        _send_state["summary"] = summary
        _send_state["log"].append(summary.get("detail", ""))
    except Exception as e:
        _send_state["log"].append(f"batch send failed: {e}")
    finally:
        _send_state["running"] = False


@app.post("/send-approved")
def send_approved(request: Request):
    """Kicks off the paced batch send in the background and returns
    immediately -- with 20-45s between emails a batch takes minutes, and the
    per-draft statuses update live in the review queue as they go out."""
    with _run_lock:
        start = not _send_state["running"]
        if start:
            _send_state.update(running=True, log=[], summary=None)
    if start:
        threading.Thread(target=_background_send, daemon=True).start()
    return RedirectResponse("/drafts?status_filter=approved&sending=1", status_code=303)


@app.get("/send-approved/status")
def send_status(request: Request):
    return JSONResponse({
        "running": _send_state["running"],
        "log": _send_state["log"][-30:],
        "summary": _send_state["summary"],
    })


# ── Pipeline run ──────────────────────────────────────────────────────────

def _background_run(company_limit: int, do_enrich: bool, do_draft: bool):
    try:
        summary = run_pipeline(
            do_enrich=do_enrich, do_draft=do_draft,
            company_limit=company_limit,
            log=lambda m: _run_state["log"].append(str(m)),
        )
        _run_state["summary"] = summary
    except Exception as e:
        _run_state["error"] = str(e)
        _run_state["log"].append(traceback.format_exc()[-1500:])
    finally:
        _run_state["running"] = False


@app.post("/run")
def trigger_run(request: Request,
                company_limit: int = Form(25),
                do_enrich: str = Form(""),
                do_draft: str = Form("")):
    # Unchecked checkboxes are simply absent from the form, so the defaults
    # must be "off" -- a default of "on" made the boxes impossible to untick.
    # Claim the running flag under the lock before starting the thread, so a
    # double-click can't launch two concurrent pipeline runs.
    with _run_lock:
        if _run_state["running"]:
            return RedirectResponse("/?busy=1", status_code=303)
        _run_state.update(running=True, log=[], summary=None, error=None)
    threading.Thread(
        target=_background_run,
        args=(int(company_limit), do_enrich == "on", do_draft == "on"),
        daemon=True,
    ).start()
    return RedirectResponse("/", status_code=303)


@app.get("/run/status")
def run_status(request: Request):
    return JSONResponse({
        "running": _run_state["running"],
        "log": _run_state["log"][-60:],
        "summary": _run_state["summary"],
        "error": _run_state["error"],
    })


# ── LinkedIn ──────────────────────────────────────────────────────────────

_LI_TABS = ("draft", "approved", "sent", "failed", "skipped")


def _background_linkedin(job):
    def log(m):
        _li_state["log"].append(str(m))
    try:
        job(log)
    except Exception as e:
        _li_state["error"] = (str(e).splitlines() or [type(e).__name__])[0]
        log(traceback.format_exc()[-1500:])
    finally:
        _li_state["running"] = False
        lb.status("")


def _start_linkedin(action, job):
    with _run_lock:
        if _li_state["running"]:
            return
        _li_stop.clear()
        _li_state.update(running=True, action=action, log=[], error=None)
    threading.Thread(target=_background_linkedin, args=(job,), daemon=True).start()


def _li_counts(rows, queue):
    matched = [r for r in rows if r["role_match"]]
    by_status = Counter(i["status"] for i in queue.values())
    return {
        "total": len(rows), "matched": len(matched),
        "emails": sum(1 for r in matched if r.get("email")),
        "checked": sum(1 for r in matched if r.get("checked_at")),
        "qualified": sum(1 for r in matched if r.get("eligible") == "yes"),
        "email_checked": sum(1 for r in matched if r.get("email_status")),
        "drafted": len(queue), "sent_today": outreach.limits(queue)["sent_today"],
        **{s: by_status[s] for s in _LI_TABS},
    }


def _li_back(tab):
    return RedirectResponse(f"/linkedin?tab={tab if tab in _LI_TABS else 'draft'}#queue",
                            status_code=303)


@app.get("/linkedin", response_class=HTMLResponse)
def linkedin_page(request: Request, role: str = "", tab: str = "draft"):
    rows = linkedin.load_rows()
    queue = outreach.load_queue()
    by_url = {r["profile_url"]: r for r in rows}
    matched = [r for r in rows if r["role_match"]]
    tab = tab if tab in _LI_TABS else "draft"
    items = [{**i, "email": by_url.get(i["profile_url"], {}).get("email", ""),
              "parts": outreach.parts(i["message"]),
              "override": i.get("blocked_by", "")}
             for i in queue.values() if i["status"] == tab]
    items.sort(key=lambda i: i.get("sent_at") or i.get("approved_at") or i["drafted_at"],
               reverse=tab in ("sent", "failed"))
    updated = None
    if linkedin.OUT_CSV.exists():
        updated = datetime.fromtimestamp(linkedin.OUT_CSV.stat().st_mtime).strftime("%b %d, %H:%M")
    return templates.TemplateResponse(request, "linkedin.html", {
        "c": _li_counts(rows, queue),
        "by_role": Counter(r["role_match"] for r in matched).most_common(),
        "shown": [r for r in matched if not role or r["role_match"] == role],
        "not_contacted": sum(1 for r in matched if r["profile_url"] not in queue
                             and (not role or r["role_match"] == role)),
        "role": role, "tab": tab, "items": items, "updated": updated,
        "session": lb.session_status(),
        "li_state": _li_state,
        "settings": outreach.load_settings(),
        "lim": outreach.limits(queue),
        # Scraping and sending drive a visible browser on this machine; Render has neither.
        "ready": importlib.util.find_spec("playwright") is not None,
    })


@app.post("/linkedin/connect")
def linkedin_connect(request: Request):
    _start_linkedin("connect", lambda log: asyncio.run(linkedin.scrape(login_only=True, log=log)))
    return RedirectResponse("/linkedin", status_code=303)


@app.post("/linkedin/scrape")
def linkedin_scrape(request: Request):
    _start_linkedin("scrape", lambda log: asyncio.run(
        linkedin.scrape(login_only=False, log=log, stop=_li_stop)))
    return RedirectResponse("/linkedin", status_code=303)


@app.post("/linkedin/emails")
def linkedin_emails(request: Request, limit: int = Form(0)):
    _start_linkedin("emails", lambda log: outreach.find_emails(
        limit=limit or None, log=log, stop=_li_stop))
    return RedirectResponse("/linkedin", status_code=303)


@app.post("/linkedin/check")
def linkedin_check(request: Request, limit: int = Form(30), role: str = Form("")):
    _start_linkedin("check", lambda log: asyncio.run(outreach.check_profiles(
        limit=max(1, min(limit, 100)), role=role or None, log=log, stop=_li_stop)))
    return RedirectResponse("/linkedin", status_code=303)


@app.post("/linkedin/drafts")
def linkedin_drafts(request: Request, limit: int = Form(20)):
    _start_linkedin("drafts", lambda log: outreach.draft_messages(
        limit=max(1, min(limit, 200)), log=log, stop=_li_stop))
    return RedirectResponse("/linkedin", status_code=303)


@app.post("/linkedin/outreach")
def linkedin_outreach_start(request: Request, role: str = Form("")):
    _start_linkedin("outreach", lambda log: outreach.start_outreach(
        role=role or None, log=log, stop=_li_stop))
    return RedirectResponse("/linkedin", status_code=303)


@app.post("/linkedin/send")
def linkedin_send(request: Request):
    _start_linkedin("send", lambda log: asyncio.run(
        outreach.send_approved(log=log, stop=_li_stop)))
    return RedirectResponse("/linkedin", status_code=303)


@app.post("/linkedin/stop")
def linkedin_stop(request: Request):
    _li_stop.set()
    return RedirectResponse("/linkedin", status_code=303)


@app.post("/linkedin/messages/approve")
def linkedin_approve(request: Request, url: str = Form(...), message: str = Form(...),
                     override: str = Form(""), back: str = Form("draft")):
    if message.strip():
        outreach.approve(url, message, override=override)
    return _li_back(back)


@app.post("/linkedin/messages/approve-all")
def linkedin_approve_all(request: Request):
    outreach.approve_clean_drafts()
    return _li_back("approved")


@app.post("/linkedin/messages/status")
def linkedin_set_status(request: Request, url: str = Form(...), to: str = Form(...),
                        back: str = Form("draft")):
    if to in ("draft", "skipped"):
        outreach.update(url, status=to, approved_at=None)
    return _li_back(back)


@app.post("/linkedin/settings")
def linkedin_settings(request: Request, daily_cap: int = Form(...), weekly_cap: int = Form(...),
                      gap_min: int = Form(...), gap_max: int = Form(...),
                      hours_start: int = Form(...), hours_end: int = Form(...),
                      weekdays_only: str = Form(""), warmup: str = Form(""),
                      review_first: str = Form(""), require_experience: str = Form(""),
                      min_exp_months: int = Form(12), check_cap: int = Form(40)):
    # Unchecked boxes are absent from the form, so absent means off.
    outreach.save_settings(daily_cap=daily_cap, weekly_cap=weekly_cap, gap_min=gap_min,
                           gap_max=gap_max, hours_start=hours_start, hours_end=hours_end,
                           weekdays_only=weekdays_only == "on", warmup=warmup == "on",
                           review_first=review_first == "on",
                           require_experience=require_experience == "on",
                           min_exp_months=min_exp_months, check_cap=check_cap)
    return RedirectResponse("/linkedin#safety", status_code=303)


@app.get("/linkedin/status")
def linkedin_status(request: Request):
    return JSONResponse({
        "running": _li_state["running"],
        "action": _li_state["action"],
        "log": _li_state["log"][-40:],
        "error": _li_state["error"],
        "connected": lb.session_status()["connected"],
        **_li_counts(linkedin.load_rows(), outreach.load_queue()),
    })


@app.get("/linkedin/live")
def linkedin_live(request: Request):
    live = lb.LIVE
    return JSONResponse({
        **{k: live[k] for k in ("active", "seq", "w", "h", "x", "y", "clicks", "label")},
        "has_frame": live["frame"] is not None,
        "running": _li_state["running"], "action": _li_state["action"],
        "error": _li_state["error"], "log": _li_state["log"][-14:],
    })


@app.get("/linkedin/frame.jpg")
def linkedin_frame(request: Request):
    frame = lb.LIVE["frame"]
    if not frame:
        return Response(status_code=204)
    return Response(frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/linkedin/connections.csv")
def linkedin_csv(request: Request):
    if not linkedin.OUT_CSV.exists():
        raise HTTPException(404, "Nothing scraped yet")
    return FileResponse(linkedin.OUT_CSV, media_type="text/csv",
                        filename="linkedin_connections.csv")


# ── Health ────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok"}
