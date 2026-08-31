"""FastAPI app: JSON API + server-rendered dashboard, one service.

Auth is a single shared password held in a signed session cookie. This app
can send email as you, so it must not be open to the internet unauthenticated
once it's on a public Render URL.
"""

import secrets
import threading
import traceback
from pathlib import Path

from fastapi import FastAPI, Request, Form, File, UploadFile, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app import config, store, sender, gmail_client, cv_parser, profiles, llm
from app.pipeline import run_pipeline

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="Job Outreach Pipeline")
app.add_middleware(SessionMiddleware, secret_key=config.SESSION_SECRET,
                   same_site="lax", https_only=False)
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@app.exception_handler(RuntimeError)
def config_error_handler(request: Request, exc: RuntimeError):
    """Missing config is the most likely first-run failure. Show what's
    missing instead of a stack trace."""
    return templates.TemplateResponse(
        request, "needs_setup.html", {"detail": str(exc)}, status_code=503)

# In-process state for the background run. Single worker by design -- see
# render.yaml, which pins --workers 1 so this stays truthful.
_run_state = {"running": False, "log": [], "summary": None, "error": None}
_run_lock = threading.Lock()

# Same pattern for the paced batch send (20-45s between emails means a full
# batch takes many minutes -- it must not run inside a request).
_send_state = {"running": False, "log": [], "summary": None}


# ── Auth ──────────────────────────────────────────────────────────────────

def _authed(request: Request) -> bool:
    if not config.DASHBOARD_PASSWORD:
        return True  # no password configured -> local dev, open
    return bool(request.session.get("authed"))


def _guard(request: Request):
    if not _authed(request):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    return templates.TemplateResponse(request, "login.html", {"error": None})


@app.post("/login")
def login(request: Request, password: str = Form(...)):
    if not config.DASHBOARD_PASSWORD or secrets.compare_digest(
            password, config.DASHBOARD_PASSWORD):
        request.session["authed"] = True
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"error": "Wrong password."},
        status_code=401)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


# ── Dashboard ─────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    if not _authed(request):
        return RedirectResponse("/login", status_code=303)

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
    if not _authed(request):
        return RedirectResponse("/login", status_code=303)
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
    if not _authed(request):
        return RedirectResponse("/login", status_code=303)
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


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: int = 0):
    if not _authed(request):
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "settings.html", {"s": store.get_settings(), "saved": bool(saved),
    })


@app.post("/settings")
def save_settings(request: Request,
                  sender_name: str = Form(""),
                  sender_headline: str = Form(""),
                  resume_summary: str = Form(""),
                  tone_instructions: str = Form(""),
                  daily_send_cap: int = Form(25)):
    _guard(request)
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
    _guard(request)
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


# ── Draft actions ─────────────────────────────────────────────────────────

@app.post("/drafts/{draft_id}/approve")
def approve_draft(request: Request, draft_id: int,
                  subject: str = Form(None), body: str = Form(None)):
    _guard(request)
    patch = {"status": "approved", "reviewed_at": store._now()}
    # Let the reviewer edit DeepSeek's text before approving.
    if subject is not None:
        patch["subject"] = subject.strip()
    if body is not None:
        patch["body"] = body.strip()
    store.update_draft(draft_id, patch)
    return RedirectResponse("/drafts", status_code=303)


@app.post("/drafts/{draft_id}/reject")
def reject_draft(request: Request, draft_id: int):
    _guard(request)
    store.update_draft(draft_id, {"status": "rejected",
                                  "reviewed_at": store._now()})
    return RedirectResponse("/drafts", status_code=303)


@app.post("/drafts/{draft_id}/send")
def send_one(request: Request, draft_id: int):
    _guard(request)
    ok, detail = sender.send_single(draft_id)
    return RedirectResponse(
        f"/drafts?status_filter={'sent' if ok else 'approved'}", status_code=303)


def _background_send():
    _send_state.update(running=True, log=[], summary=None)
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
    _guard(request)
    if not _send_state["running"]:
        threading.Thread(target=_background_send, daemon=True).start()
    return RedirectResponse("/drafts?status_filter=approved&sending=1", status_code=303)


@app.get("/send-approved/status")
def send_status(request: Request):
    _guard(request)
    return JSONResponse({
        "running": _send_state["running"],
        "log": _send_state["log"][-30:],
        "summary": _send_state["summary"],
    })


# ── Pipeline run ──────────────────────────────────────────────────────────

def _background_run(company_limit: int, do_enrich: bool, do_draft: bool):
    with _run_lock:
        _run_state.update(running=True, log=[], summary=None, error=None)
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
                do_enrich: str = Form("on"),
                do_draft: str = Form("on")):
    _guard(request)
    if _run_state["running"]:
        return RedirectResponse("/?busy=1", status_code=303)
    threading.Thread(
        target=_background_run,
        args=(int(company_limit), do_enrich == "on", do_draft == "on"),
        daemon=True,
    ).start()
    return RedirectResponse("/", status_code=303)


@app.get("/run/status")
def run_status(request: Request):
    _guard(request)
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
