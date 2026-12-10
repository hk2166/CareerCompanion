"""FastAPI app: JSON API + server-rendered dashboard, one service.

Two modes (app/accounts.py):
  * Local copy, no APP_SECRET_KEY: no login, one user. This app can send
    email as you, so keep it bound to 127.0.0.1 (start.sh does).
  * Hosted copy, APP_SECRET_KEY set: every page but /login, /invite/<token>
    and /health needs a login. The admin (user 1) invites people from
    /admin; each person has their own drafts, settings, resume and Gmail.
"""

import threading
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx
from fastapi import FastAPI, Request, Form, File, UploadFile, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates
from postgrest.exceptions import APIError

from app import (config, store, sender, gmail_client, cv_parser, profiles, llm,
                 resume, export, accounts, tenant)
from app.pipeline import run_pipeline

BASE_DIR = Path(__file__).resolve().parent

@asynccontextmanager
async def _lifespan(app):
    """Hosted copy: copy the owner's profile onto the disk the first time,
    and create the first admin from ADMIN_EMAIL / ADMIN_PASSWORD."""
    if accounts.enabled():
        try:
            accounts.seed_owner_profile()
            accounts.bootstrap_admin()
        except Exception as e:  # noqa: BLE001 -- the login page shows what's wrong
            print(f"Accounts setup: {e}")
    yield


app = FastAPI(title="Job Outreach Pipeline", lifespan=_lifespan)
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.globals["storage_label"] = store.backend_label
templates.env.globals["env_changed"] = config.env_changed_since_start
templates.env.globals["me"] = tenant.user
templates.env.globals["accounts_on"] = accounts.enabled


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

# ── Logins ────────────────────────────────────────────────────────────────

def _is_public(path):
    return path in ("/login", "/health") or path.startswith("/invite/")


def _error_response(request, exc):
    """The setup-problem pages above, for errors raised in the middleware
    (which runs outside FastAPI's own exception handling)."""
    for kind, handler in ((APIError, db_error_handler),
                          (httpx.TransportError, db_unreachable_handler),
                          (RuntimeError, config_error_handler)):
        if isinstance(exc, kind):
            return handler(request, exc)
    raise exc


@app.middleware("http")
async def accounts_middleware(request: Request, call_next):
    """Hosted copy: find the logged-in user, send everyone else to /login,
    keep /admin to the admin, and make the user current for the request
    (app/tenant.py) so storage reads and writes only their data."""
    path = request.url.path
    if not accounts.enabled():
        if path.startswith("/admin") or path.startswith("/invite/"):
            return Response("Accounts are off: set APP_SECRET_KEY to use them.",
                            status_code=404)
        if path in ("/login", "/logout"):
            return RedirectResponse("/", status_code=303)
        return await call_next(request)

    try:
        user = await run_in_threadpool(
            accounts.user_from_session, request.cookies.get(accounts.COOKIE_NAME))
    except Exception as exc:  # noqa: BLE001 -- shown as a setup page
        return _error_response(request, exc)

    if user is None and not _is_public(path):
        if request.method == "GET" and _wants_html(request):
            return RedirectResponse(f"/login?next={quote(path)}", status_code=303)
        if request.method == "POST":
            return RedirectResponse("/login", status_code=303)
        return JSONResponse({"error": "log in first"}, status_code=401)
    if path.startswith("/admin") and (user or {}).get("role") != "admin":
        return Response("Only the admin can open this page.", status_code=403)

    token = tenant.set_user(user)
    try:
        return await call_next(request)
    finally:
        tenant.reset(token)


# In-process state for the background run. Single worker by design -- see
# render.yaml, which pins --workers 1 so this stays truthful. One run at a
# time for everyone: the fetch and contact lookup are shared, and running
# two at once would spend credits on the same companies twice.
_run_state = {"running": False, "log": [], "summary": None, "error": None,
              "user_id": None, "user_name": ""}
_run_lock = threading.Lock()

# Same pattern for the paced batch send (20-45s between emails means a full
# batch takes many minutes -- it must not run inside a request). One state
# per user: each sends from their own Gmail, so their batches run side by side.
_send_states = {}


def _send_state():
    return _send_states.setdefault(
        tenant.user_id(), {"running": False, "log": [], "summary": None})


def _run_view():
    """What the current user may see of the run: someone else's run shows
    as busy, without its log (it names the contacts drafted for them)."""
    mine = _run_state["user_id"] in (None, tenant.user_id())
    if mine or tenant.is_admin():
        return {**_run_state, "other": not mine}
    return {"running": _run_state["running"], "log": [], "summary": None,
            "error": None, "other": True, "user_name": ""}


# ── Dashboard ─────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    counts = store.count_drafts_by_status()
    settings = store.get_settings()
    gmail_ok, gmail_detail = (False, "not configured")
    if gmail_client.method():
        gmail_ok, gmail_detail = gmail_client.check_connection()
    runs_left = None
    if accounts.enabled() and not tenant.is_admin():
        runs_left = max(0, config.MAX_RUNS_PER_USER_PER_DAY
                        - store.runs_started_today(tenant.user_id()))

    return templates.TemplateResponse(request, "dashboard.html", {"counts": counts,
        "pending": counts.get("pending_review", 0),
        "approved": counts.get("approved", 0),
        "sent": counts.get("sent", 0),
        "failed": counts.get("failed", 0),
        "bad_address": counts.get("undeliverable", 0) + counts.get("bounced", 0),
        "sent_today": store.sent_today_count(),
        "daily_cap": settings.get("daily_send_cap", 25),
        "runs": store.recent_runs(5),
        "run_state": _run_view(),
        "runs_left": runs_left,
        "max_companies": (config.USER_MAX_COMPANIES_PER_RUN
                          if runs_left is not None else 200),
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


templates.env.globals["owner_profile"] = lambda: (tenant.profile_dir() / "profile.json").exists()


def _account_context():
    """The Settings page's account and Gmail panels (hosted copy only)."""
    user = tenant.user()
    if not user:
        return {}
    user = store.get_user(user["id"]) or user
    env_gmail = tenant.is_owner() and bool(config.SENDER_EMAIL) and (
        bool(config.GMAIL_APP_PASSWORD) or bool(config.GOOGLE_REFRESH_TOKEN))
    return {"account": user, "gmail_state": accounts.gmail_status(user),
            "env_gmail": env_gmail}


def _settings_page(request, status_code=200, **extra):
    ctx = {"s": store.get_settings(), "saved": False, **_account_context(), **extra}
    return templates.TemplateResponse(request, "settings.html", ctx,
                                      status_code=status_code)


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: int = 0, gmail: str = "",
                  password: int = 0, welcome: int = 0):
    notice = {"saved": "Gmail app password saved and checked with Gmail.",
              "removed": "Gmail app password removed. Sending is off until you add one."
              }.get(gmail)
    if password:
        notice = "Password changed. Other browsers you were logged in on are logged out."
    return _settings_page(request, saved=bool(saved), account_notice=notice,
                          welcome=bool(welcome))


@app.post("/settings/gmail")
def save_gmail(request: Request, sender_email: str = Form(""),
               app_password: str = Form("")):
    user = tenant.user()
    if not user:
        raise HTTPException(status_code=404)
    address = accounts.normalize_email(sender_email)
    problem = (None if accounts.valid_email(address) else "Enter your Gmail address.") \
        or accounts.app_password_problem(app_password) \
        or gmail_client.verify_app_password(address, app_password)
    if problem:
        return _settings_page(request, status_code=400, gmail_error=problem,
                              gmail_address=address)
    accounts.save_gmail(user["id"], address, app_password)
    gmail_client.forget_check()
    return RedirectResponse("/settings?gmail=saved", status_code=303)


@app.post("/settings/gmail/remove")
def remove_gmail(request: Request):
    user = tenant.user()
    if not user:
        raise HTTPException(status_code=404)
    accounts.forget_gmail(user["id"])
    gmail_client.forget_check()
    return RedirectResponse("/settings?gmail=removed", status_code=303)


@app.post("/settings/password")
def change_password(request: Request, current_password: str = Form(""),
                    new_password: str = Form(""), confirm_password: str = Form("")):
    user = tenant.user()
    if not user:
        raise HTTPException(status_code=404)
    user = store.get_user(user["id"])
    problem = (None if accounts.check_password(current_password, user["password_hash"])
               else "Your current password isn't right.") \
        or accounts.password_problem(new_password, confirm_password)
    if problem:
        return _settings_page(request, status_code=400, password_error=problem)
    user = store.update_user(user["id"], {"password_hash": accounts.hash_password(new_password)})
    resp = RedirectResponse("/settings?password=1", status_code=303)
    _set_session_cookie(request, resp, user)
    return resp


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
        "daily_send_cap": max(0, min(200, int(daily_send_cap))),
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
        return _settings_page(request, status_code=400, s=current, cv_error=str(e))

    # Pre-fill the form with what was extracted but do NOT save yet -- same
    # review-before-commit pattern as the draft queue. Nothing is persisted
    # until you actually click Save below.
    preview = {
        **current,
        "sender_name": profile.name,
        "sender_headline": profile.headline,
        "resume_summary": profile.resume_summary,
    }
    return _settings_page(
        request, s=preview,
        cv_notice=f"Extracted from {cv_file.filename}. Review the fields below, "
                  f"edit anything that's off, then click Save to keep it. "
                  f"Your CV file is kept and attached to your emails.")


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


def _background_send(user, state):
    with tenant.acting_as(user):
        try:
            summary = sender.send_approved_batch(
                log=lambda m: state["log"].append(str(m)))
            state["summary"] = summary
            state["log"].append(summary.get("detail", ""))
        except Exception as e:
            state["log"].append(f"batch send failed: {e}")
        finally:
            state["running"] = False


@app.post("/send-approved")
def send_approved(request: Request):
    """Kicks off the paced batch send in the background and returns
    immediately -- with 20-45s between emails a batch takes minutes, and the
    per-draft statuses update live in the review queue as they go out."""
    state = _send_state()
    with _run_lock:
        start = not state["running"]
        if start:
            state.update(running=True, log=[], summary=None)
    if start:
        threading.Thread(target=_background_send, args=(tenant.user(), state),
                         daemon=True).start()
    return RedirectResponse("/drafts?status_filter=approved&sending=1", status_code=303)


@app.get("/send-approved/status")
def send_status(request: Request):
    state = _send_state()
    return JSONResponse({
        "running": state["running"],
        "log": state["log"][-30:],
        "summary": state["summary"],
    })


# ── Pipeline run ──────────────────────────────────────────────────────────

def _background_run(user, company_limit: int, do_enrich: bool, do_draft: bool):
    """Fetch and contact lookup are shared; drafting writes drafts for the
    user who started the run, from their own profile."""
    with tenant.acting_as(user):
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
    company_limit = max(1, int(company_limit))
    user = tenant.user()
    if accounts.enabled() and not tenant.is_admin():
        company_limit = min(company_limit, config.USER_MAX_COMPANIES_PER_RUN)
        if store.runs_started_today(user["id"]) >= config.MAX_RUNS_PER_USER_PER_DAY:
            return RedirectResponse("/?run_limit=1", status_code=303)
    with _run_lock:
        if _run_state["running"]:
            return RedirectResponse("/?busy=1", status_code=303)
        _run_state.update(running=True, log=[], summary=None, error=None,
                          user_id=tenant.user_id(),
                          user_name=(user or {}).get("name") or (user or {}).get("email") or "")
    threading.Thread(
        target=_background_run,
        args=(user, company_limit, do_enrich == "on", do_draft == "on"),
        daemon=True,
    ).start()
    return RedirectResponse("/", status_code=303)


@app.get("/run/status")
def run_status(request: Request):
    view = _run_view()
    return JSONResponse({
        "running": view["running"],
        "log": view["log"][-60:],
        "summary": view["summary"],
        "error": view["error"],
        "other": view["other"],
    })


# ── Login, invite links, admin ────────────────────────────────────────────

def _set_session_cookie(request, response, user):
    response.set_cookie(
        accounts.COOKIE_NAME, accounts.make_session(user),
        max_age=accounts.SESSION_DAYS * 86400, httponly=True, samesite="lax",
        secure=request.url.scheme == "https", path="/")


def _safe_next(target):
    """Only a path on this site: never //host or a full URL."""
    if target and target.startswith("/") and not target.startswith("//") \
            and "\\" not in target:
        return target
    return "/"


def _client_ip(request):
    return request.client.host if request.client else ""


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/"):
    if tenant.user():
        return RedirectResponse(_safe_next(next), status_code=303)
    accounts.bootstrap_admin()
    return templates.TemplateResponse(request, "login.html", {
        "next": _safe_next(next), "needs_admin_env": accounts.needs_admin_env()})


@app.post("/login")
def login_submit(request: Request, email: str = Form(""), password: str = Form(""),
                 next: str = Form("/")):
    user, error = accounts.login(email, password, _client_ip(request))
    if error:
        return templates.TemplateResponse(request, "login.html", {
            "next": _safe_next(next), "error": error, "email": email,
            "needs_admin_env": accounts.needs_admin_env()}, status_code=400)
    resp = RedirectResponse(_safe_next(next), status_code=303)
    _set_session_cookie(request, resp, user)
    return resp


@app.post("/logout")
def logout(request: Request):
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(accounts.COOKIE_NAME, path="/")
    return resp


def _invite_page(request, token, invite, status_code=200, **extra):
    target = store.get_user(invite["user_id"]) if invite.get("kind") == "reset" else None
    return templates.TemplateResponse(request, "invite.html", {
        "token": token, "invite": invite, "reset_user": target,
        "invite_days": config.INVITE_DAYS, **extra}, status_code=status_code)


@app.get("/invite/{token}", response_class=HTMLResponse)
def invite_page(request: Request, token: str):
    invite = accounts.find_invite(token)
    problem = accounts.invite_problem(invite)
    if problem:
        return templates.TemplateResponse(request, "invite.html", {
            "problem": problem}, status_code=410 if invite else 404)
    return _invite_page(request, token, invite, form={})


@app.post("/invite/{token}")
def invite_submit(request: Request, token: str,
                  name: str = Form(""), email: str = Form(""),
                  password: str = Form(""), confirm_password: str = Form(""),
                  sender_email: str = Form(""), app_password: str = Form(""),
                  consent: str = Form("")):
    invite = accounts.find_invite(token)
    problem = accounts.invite_problem(invite)
    if problem:
        return templates.TemplateResponse(request, "invite.html", {
            "problem": problem}, status_code=410 if invite else 404)

    if invite.get("kind") == "reset":
        user = store.get_user(invite["user_id"])
        error = (None if user else "That account no longer exists.") \
            or accounts.password_problem(password, confirm_password)
        if error:
            return _invite_page(request, token, invite, 400, error=error, form={})
        if not store.claim_invite(invite["id"], used_by=user["id"]):
            return templates.TemplateResponse(request, "invite.html", {
                "problem": "This link has already been used."}, status_code=410)
        user = store.update_user(user["id"], {
            "password_hash": accounts.hash_password(password)})
        resp = RedirectResponse("/", status_code=303)
        _set_session_cookie(request, resp, user)
        return resp

    email = accounts.normalize_email(invite.get("email") or email)
    gmail = accounts.normalize_email(sender_email) or email
    form = {"name": name.strip(), "email": email, "sender_email": gmail}
    error = (None if name.strip() else "Enter your name.") \
        or (None if accounts.valid_email(email) else "Enter your email address.") \
        or (None if not store.get_user_by_email(email)
            else "An account with that email already exists. Log in instead.") \
        or accounts.password_problem(password, confirm_password) \
        or (None if accounts.valid_email(gmail) else "Enter your Gmail address.") \
        or accounts.app_password_problem(app_password) \
        or (None if consent == "on" else
            "Tick the box to confirm you agree to the app sending from your Gmail.") \
        or gmail_client.verify_app_password(gmail, app_password)
    if error:
        return _invite_page(request, token, invite, 400, error=error, form=form)

    if not store.claim_invite(invite["id"]):
        return templates.TemplateResponse(request, "invite.html", {
            "problem": "This link has already been used."}, status_code=410)
    try:
        user = store.create_user({
            "email": email, "name": name.strip()[:100], "role": "user",
            "password_hash": accounts.hash_password(password)})
    except ValueError as e:
        store.update_invite(invite["id"], {"used_at": None})
        return _invite_page(request, token, invite, 400, error=str(e), form=form)
    store.update_invite(invite["id"], {"used_by": user["id"]})
    accounts.save_gmail(user["id"], gmail, app_password)
    user = store.get_user(user["id"])
    resp = RedirectResponse("/settings?welcome=1", status_code=303)
    _set_session_cookie(request, resp, user)
    return resp


@app.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request, created: int = 0, done: str = ""):
    users = store.list_users()
    for u in users:
        u["gmail_state"] = accounts.gmail_status(u)
    base = str(request.base_url).rstrip("/")
    invites = accounts.pending_invites()
    by_id = {u["id"]: u for u in users}
    for inv in invites:
        inv["link"] = f"{base}/invite/{inv['token']}" if inv.get("token") else ""
        inv["for_user"] = by_id.get(inv.get("user_id"))
    return templates.TemplateResponse(request, "admin.html", {
        "users": users, "invites": invites, "created": created, "done": done,
        "invite_days": config.INVITE_DAYS,
        "max_runs": config.MAX_RUNS_PER_USER_PER_DAY,
        "max_companies": config.USER_MAX_COMPANIES_PER_RUN,
    })


@app.post("/admin/invites")
def admin_create_invite(request: Request, email: str = Form(""), note: str = Form("")):
    email = accounts.normalize_email(email)
    if email and not accounts.valid_email(email):
        return RedirectResponse("/admin?done=bad_email", status_code=303)
    if email and store.get_user_by_email(email):
        return RedirectResponse("/admin?done=exists", status_code=303)
    row, _ = accounts.create_invite(email=email, note=note, created_by=tenant.user_id())
    return RedirectResponse(f"/admin?created={row['id']}", status_code=303)


@app.post("/admin/invites/{invite_id}/revoke")
def admin_revoke_invite(request: Request, invite_id: int):
    store.delete_invite(invite_id)
    return RedirectResponse("/admin?done=revoked", status_code=303)


def _other_user(user_id):
    """A user the admin may change: not the admin's own account."""
    user = store.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404)
    if user["id"] == tenant.user_id():
        raise HTTPException(status_code=400, detail="not your own account")
    return user


@app.post("/admin/users/{user_id}/disable")
def admin_disable_user(request: Request, user_id: int):
    _other_user(user_id)
    store.update_user(user_id, {"disabled": True})
    return RedirectResponse("/admin?done=disabled", status_code=303)


@app.post("/admin/users/{user_id}/enable")
def admin_enable_user(request: Request, user_id: int):
    _other_user(user_id)
    store.update_user(user_id, {"disabled": False})
    return RedirectResponse("/admin?done=enabled", status_code=303)


@app.post("/admin/users/{user_id}/reset")
def admin_reset_link(request: Request, user_id: int):
    user = _other_user(user_id)
    row, _ = accounts.create_invite(kind="reset", user_id=user["id"],
                                    email=user["email"], created_by=tenant.user_id())
    return RedirectResponse(f"/admin?created={row['id']}", status_code=303)


@app.post("/admin/users/{user_id}/forget-gmail")
def admin_forget_gmail(request: Request, user_id: int):
    _other_user(user_id)
    accounts.forget_gmail(user_id)
    gmail_client.forget_check(user_id)
    return RedirectResponse("/admin?done=gmail_removed", status_code=303)


# ── Health ────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok"}
