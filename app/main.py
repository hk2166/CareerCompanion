"""FastAPI app: JSON API + server-rendered dashboard, one service.

Auth is a single shared password held in a signed session cookie. This app
can send email as you, so it must not be open to the internet unauthenticated
once it's on a public Render URL.
"""

import secrets
import threading
import traceback
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Form, File, UploadFile, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app import config, store, sender, gmail_client, cv_parser, export
from app.pipeline import run_pipeline

BASE_DIR = Path(__file__).resolve().parent

@asynccontextmanager
async def _lifespan(app: FastAPI):
    # A restart (redeploy on Render, --reload during dev) kills the
    # background pipeline thread, so any run row still 'running' at boot is
    # a zombie -- mark it failed instead of letting it sit 'running'
    # forever in the dashboard. Best-effort: on a fresh install Supabase
    # isn't configured yet and the needs_setup flow handles that instead.
    try:
        cleaned = store.mark_abandoned_runs()
        if cleaned:
            print(f"Marked {cleaned} abandoned run(s) as failed.")
    except Exception:
        pass
    yield


app = FastAPI(title="GTM Outreach Pipeline", lifespan=_lifespan)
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
        "model": config.DEEPSEEK_MODEL,
    })


@app.get("/drafts", response_class=HTMLResponse)
def drafts_page(request: Request, status_filter: str = "pending_review"):
    if not _authed(request):
        return RedirectResponse("/login", status_code=303)
    rows = store.draft_queue(
        status=None if status_filter == "all" else status_filter, limit=200)
    return templates.TemplateResponse(request, "drafts.html", {"drafts": rows, "status_filter": status_filter,
        "counts": store.count_drafts_by_status(),
    })


@app.get("/companies", response_class=HTMLResponse)
def companies_page(request: Request):
    if not _authed(request):
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "companies.html", {"companies": store.list_companies(300),
    })


@app.get("/export/csv")
def export_csv(request: Request):
    if not _authed(request):
        return RedirectResponse("/login", status_code=303)
    csv_text, filename = export.build_csv()
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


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
    ok, detail = sender.send_draft(draft_id)
    return RedirectResponse(
        f"/drafts?status_filter={'sent' if ok else 'approved'}", status_code=303)


@app.post("/send-approved")
def send_approved(request: Request):
    _guard(request)
    sender.send_approved_batch()
    return RedirectResponse("/drafts?status_filter=sent", status_code=303)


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
                company_limit: int = Form(1000),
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
