"""CareerCompanion's single-user dashboard. Serve on the loopback interface."""

import mimetypes
import threading
import traceback
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request, Form, File, UploadFile, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates

from app import (config, store, sender, gmail_client, cv_parser, profiles, llm,
                 resume, export)
from app.pipeline import run_pipeline

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="CareerCompanion")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.globals["storage_label"] = store.backend_label
templates.env.globals["env_changed"] = config.env_changed_since_start
templates.env.globals["review_version"] = store.review_version


@app.middleware("http")
async def local_only(request: Request, call_next):
    """This service can send mail. Reject nonlocal clients and foreign forms."""
    peer = request.client.host if request.client else ""
    host = request.url.hostname
    local = {"127.0.0.1", "::1", "localhost"}
    # TestClient uses a synthetic ASGI peer that cannot occur on a TCP socket.
    if peer == "testclient":
        local.add("testserver")
    if host not in local or (peer != "testclient" and peer not in local):
        return Response("Open CareerCompanion on this computer.", status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        expected = f"{request.url.scheme}://{request.url.netloc}"
        if ((origin and origin != expected)
                or request.headers.get("sec-fetch-site") in ("cross-site", "same-site")):
            return Response("Use the local dashboard to submit this form.", status_code=403)
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Cache-Control"] = "no-store"
    return response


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


# The launcher uses a single worker. Network and model work runs off the event loop.
_run_state = {"running": False, "log": [], "summary": None, "error": None}
_run_lock = threading.Lock()
_send_state = {"running": False, "log": [], "summary": None}


# ── Dashboard ─────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    counts = store.count_drafts_by_status()
    settings = store.get_settings()
    return templates.TemplateResponse(request, "dashboard.html", {"counts": counts,
        "pending": counts.get("pending_review", 0),
        "approved": counts.get("approved", 0),
        "sent": counts.get("sent", 0),
        "failed": counts.get("failed", 0),
        "bad_address": counts.get("undeliverable", 0) + counts.get("bounced", 0),
        "sent_today": store.sent_today_count(),
        "daily_cap": settings.get("daily_send_cap", 15),
        "runs": store.recent_runs(5),
        "run_state": dict(_run_state),
        "manual_jobs": store.manual_jobs(),
        "gmail_configured": bool(gmail_client.method()),
        "gmail_check": gmail_client.recent_check(),
        "profile_set": profiles.has_profile(settings),
        "model": llm.active_model(),
    })


@app.post("/gmail/check")
def check_gmail():
    gmail_client.check_connection()
    return RedirectResponse("/", status_code=303)


@app.get("/drafts", response_class=HTMLResponse)
def drafts_page(request: Request, status_filter: str = "pending_review",
                track: str = "all", approved: int | None = None, skipped: int = 0):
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
        "bulk_approved": approved, "skipped": skipped,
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


def _settings_page(request, status_code=200, **extra):
    ctx = {"s": store.get_settings(), "saved": False,
           "attachment_label": profiles.attachment_label(), **extra}
    return templates.TemplateResponse(request, "settings.html", ctx, status_code=status_code)


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: int = 0):
    return _settings_page(request, saved=bool(saved))


@app.post("/settings")
def save_settings(request: Request,
                  sender_name: str = Form(""),
                  sender_headline: str = Form(""),
                  resume_summary: str = Form(""),
                  tone_instructions: str = Form(""),
                  daily_send_cap: int = Form(15), cv_token: str = Form("")):
    patch = {
        "sender_name": sender_name.strip(),
        "sender_headline": sender_headline.strip(),
        "resume_summary": resume_summary.strip(),
        "tone_instructions": tone_instructions.strip(),
        "daily_send_cap": max(0, min(200, daily_send_cap)),
    }
    try:
        if cv_token:
            patch["cv_file"] = cv_token
        store.save_settings(patch)
    except (OSError, ValueError) as exc:
        return _settings_page(request, status_code=400, cv_error=str(exc), s=patch)
    return RedirectResponse("/settings?saved=1", status_code=303)


@app.post("/settings/upload-cv")
def upload_cv(request: Request, cv_file: UploadFile = File(...)):
    # FastAPI executes synchronous routes in its thread pool, including the
    # PDF/DOCX parser and blocking model call. Never read an unbounded file.
    try:
        raw = cv_file.file.read(cv_parser.MAX_UPLOAD_BYTES + 1)
        profile = cv_parser.profile_from_upload(raw, cv_file.filename)
        token = profiles.stage_cv(raw, cv_file.filename)
    except Exception as exc:
        return _settings_page(request, status_code=400, cv_error=str(exc))
    preview = {**store.get_settings(), "sender_name": profile.name,
               "sender_headline": profile.headline, "resume_summary": profile.resume_summary}
    return _settings_page(
        request, s=preview, cv_token=token,
        cv_notice=f"Extracted from {cv_file.filename}. Review the fields and click Save "
                  "within 24 hours to keep this CV. Your current attachment is unchanged.")


# ── Resume editor ─────────────────────────────────────────────────────────

@app.get("/resume", response_class=HTMLResponse)
def resume_page(request: Request):
    data, source = resume.load()
    return templates.TemplateResponse(request, "resume.html", {
        "data": data, "source": source,
        "tracks": resume.TRACKS, "track_labels": profiles.TRACK_LABELS,
    })


def _file_response(data, filename, download=False):
    disposition = "attachment" if download else "inline"
    fallback = filename if filename.isascii() else "Resume" + Path(filename).suffix
    encoded = quote(filename, safe="")
    media = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    return Response(data, media_type=media, headers={
        "Content-Disposition": f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{encoded}",
        "Cache-Control": "no-store",
    })


@app.post("/resume/preview")
async def resume_preview(request: Request, track: str = "dev"):
    """Renders the unsaved editor state -- this is the live preview."""
    try:
        data = resume.normalize(await request.json())
        pdf = await run_in_threadpool(resume.render_track_pdf, track, data)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    return _file_response(pdf, "preview.pdf")


@app.post("/resume/save")
async def resume_save(request: Request):
    try:
        data = await run_in_threadpool(resume.save, await request.json())
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except OSError as e:
        return JSONResponse({"error": f"couldn't write the resume file: {e}"},
                            status_code=500)
    return JSONResponse({"ok": True, "data": data})


@app.post("/resume/undo-save")
def resume_undo_save(request: Request):
    """Restores the version before the last save (one level of undo)."""
    previous = resume.undo()
    if not previous:
        return JSONResponse({"error": "no earlier saved version"}, status_code=404)
    return JSONResponse({"ok": True, "data": previous})


@app.get("/resume/{track}.pdf")
def resume_download(request: Request, track: str):
    """The saved resume including any phone field. Emailed PDFs omit that field."""
    if track not in resume.TRACKS:
        raise HTTPException(status_code=404)
    data, _ = resume.load()
    name = f"{sender.attachment_stem(data)}_Resume_{track}.pdf"
    return _file_response(resume.render_track_pdf(track, data), name, download=True)


# ── Draft actions ─────────────────────────────────────────────────────────

@app.get("/drafts/{draft_id}/attachment")
def draft_attachment(draft_id: int):
    """Download the same bytes that would be attached if sent now."""
    draft = store.get_draft(draft_id)
    attachment = sender._resume_attachment(draft) if draft else None
    if not attachment:
        raise HTTPException(404, "No attachment available")
    return _file_response(*attachment, download=True)


@app.post("/drafts/{draft_id}/approve")
def approve_draft(request: Request, draft_id: int,
                  subject: str = Form(...), body: str = Form(...),
                  version: str = Form(...)):
    if not subject.strip() or not body.strip():
        raise HTTPException(400, "Both the subject and body are required.")
    approved = store.approve_reviewed(draft_id, version, subject, body)
    return RedirectResponse("/drafts" if approved else "/drafts?skipped=1", status_code=303)


@app.post("/drafts/approve-all")
def approve_all_drafts(request: Request, draft_ids: list[int] = Form([]),
                       versions: list[str] = Form([]), track: str = Form("all")):
    if len(versions) != len(draft_ids):
        raise HTTPException(400, "Refresh the review queue and check the drafts again.")
    n = store.approve_drafts(draft_ids, dict(zip(draft_ids, versions)))
    return RedirectResponse(
        f"/drafts?status_filter=pending_review&track={quote(track)}&approved={n}"
        f"&skipped={len(set(draft_ids)) - n}", status_code=303)


@app.post("/drafts/{draft_id}/reject")
def reject_draft(request: Request, draft_id: int):
    store.update_draft_if_status(draft_id, {"status": "rejected",
                                            "reviewed_at": store._now()},
                                 ["pending_review", "approved"])
    return RedirectResponse("/drafts", status_code=303)


@app.post("/drafts/{draft_id}/send")
def send_one(request: Request, draft_id: int):
    ok, detail = sender.send_single(draft_id)
    if not ok:
        store.update_draft_if_status(draft_id, {"error": detail[:500]}, ["approved"])
    # Land on whichever tab the draft ended up in (sent, still approved,
    # or undeliverable), where its reason is shown.
    status = (store.get_draft(draft_id) or {}).get("status") or "approved"
    return RedirectResponse(f"/drafts?status_filter={status}", status_code=303)


@app.post("/drafts/{draft_id}/resolve")
def resolve_send(draft_id: int, result: str = Form(...)):
    if result not in ("sent", "absent"):
        raise HTTPException(400, "Check Gmail Sent before resolving this message.")
    updated = store.resolve_delivery(draft_id, delivered=result == "sent")
    status = updated["status"] if updated else "sending"
    return RedirectResponse(f"/drafts?status_filter={status}", status_code=303)


def _background_send(state):
    try:
        summary = sender.send_approved_batch(log=lambda m: state["log"].append(str(m)))
        state["summary"] = summary
        state["log"].append(summary.get("detail", ""))
    except Exception as exc:
        state["summary"] = {"detail": f"Batch stopped. Check delivery status. {exc}"}
    finally:
        state["running"] = False


@app.post("/send-approved")
def send_approved(request: Request):
    """Kicks off the paced batch send in the background and returns
    immediately -- with 20-45s between emails a batch takes minutes, and the
    per-draft statuses update live in the review queue as they go out."""
    state = _send_state
    with _run_lock:
        start = not state["running"]
        if start:
            state.update(running=True, log=[], summary=None)
    if start:
        threading.Thread(target=_background_send, args=(state,),
                         daemon=True).start()
    return RedirectResponse("/drafts?status_filter=approved&sending=1", status_code=303)


@app.get("/send-approved/status")
def send_status(request: Request):
    state = _send_state
    return JSONResponse({
        "running": state["running"],
        "log": state["log"][-30:],
        "summary": state["summary"],
    })


# ── Pipeline run ──────────────────────────────────────────────────────────

def _background_run(company_limit: int, do_enrich: bool, do_draft: bool):
    try:
        _run_state["summary"] = run_pipeline(
            do_enrich=do_enrich, do_draft=do_draft, company_limit=company_limit,
            log=lambda m: _run_state["log"].append(str(m)))
    except Exception as exc:
        _run_state["error"] = str(exc)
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
    company_limit = max(1, min(200, company_limit))
    with _run_lock:
        if _run_state["running"]:
            return RedirectResponse("/?busy=1", status_code=303)
        _run_state.update(running=True, log=[], summary=None, error=None)
    threading.Thread(
        target=_background_run,
        args=(company_limit, do_enrich == "on", do_draft == "on"),
        daemon=True,
    ).start()
    return RedirectResponse("/", status_code=303)


@app.get("/run/status")
def run_status(request: Request):
    view = dict(_run_state)
    return JSONResponse({
        "running": view["running"],
        "log": view["log"][-60:],
        "summary": view["summary"],
        "error": view["error"],
    })


# ── Health ────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok"}
