"""FastAPI app: JSON API + server-rendered dashboard, one service.

There is no login. This app can send email as you, so keep it bound to
127.0.0.1 (start.sh does) rather than exposing it on a public URL.
"""

import threading
import traceback
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, Request, Form, File, UploadFile, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates

from app import (config, store, sender, gmail_client, cv_parser, profiles, llm,
                 resume, export)
from app.pipeline import run_pipeline

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="Job Outreach Pipeline")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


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


# ── Dashboard ─────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    counts = store.count_drafts_by_status()
    settings = store.get_settings()
    gmail_ok, gmail_detail = (False, "not configured")
    if config.GOOGLE_REFRESH_TOKEN:
        gmail_ok, gmail_detail = gmail_client.check_connection()

    return templates.TemplateResponse(request, "dashboard.html", {"counts": counts,
        "pending": counts.get("pending_review", 0),
        "approved": counts.get("approved", 0),
        "sent": counts.get("sent", 0),
        "failed": counts.get("failed", 0),
        "sent_today": store.sent_today_count(),
        "daily_cap": settings.get("daily_send_cap", 25),
        "runs": store.recent_runs(5),
        "run_state": _run_state,
        "gmail_ok": gmail_ok,
        "gmail_detail": gmail_detail,
        "profile_set": bool((settings.get("resume_summary") or "").strip()),
        "model": llm.active_model(),
    })


@app.get("/drafts", response_class=HTMLResponse)
def drafts_page(request: Request, status_filter: str = "pending_review",
                track: str = "all"):
    rows = store.draft_queue(
        status=None if status_filter == "all" else status_filter,
        track=None if track == "all" else track,
        limit=200)
    return templates.TemplateResponse(request, "drafts.html", {
        "drafts": rows,
        "status_filter": status_filter,
        "track": track,
        "counts": store.count_drafts_by_status(),
        "track_counts": store.count_drafts_by_track(),
        "track_labels": profiles.TRACK_LABELS,
        "resume_files": profiles.RESUME_FILES,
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
                     f"edit anything that's off, then click Save to keep it.",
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
    name = f"{profiles.NAME.replace(' ', '_')}_Resume_{track}.pdf"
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


@app.post("/drafts/{draft_id}/reject")
def reject_draft(request: Request, draft_id: int):
    store.update_draft_if_status(draft_id, {"status": "rejected",
                                            "reviewed_at": store._now()},
                                 ["pending_review", "approved"])
    return RedirectResponse("/drafts", status_code=303)


@app.post("/drafts/{draft_id}/send")
def send_one(request: Request, draft_id: int):
    ok, detail = sender.send_single(draft_id)
    return RedirectResponse(
        f"/drafts?status_filter={'sent' if ok else 'approved'}", status_code=303)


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


# ── Health ────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok"}
