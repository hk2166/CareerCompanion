# Shareable Local Build Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn CareerCompanion into a zip anyone can unzip, set up with one `./setup.sh`, and run on their own Mac or Linux machine. They can use optional Supabase, their own CV, any of three AI providers, and Gmail via an App Password.

**Architecture:**
- `app/store.py` becomes a thin facade over two backends: today's Supabase code, moved verbatim, and a new JSON-file backend. Which one runs is decided at call time from `.env`.
- Everything personal moves out of the code into `profile/`, which the zip never includes. With no profile, the app runs from Settings plus an uploaded CV.
- `app/llm.py` gains an ordered provider chain.
- `app/gmail_client.py` gains an SMTP path.
- A bash `setup.sh`, compatible with bash 3.2, drives Python helpers for everything risky.

**Tech Stack:** Python 3.11/3.12, FastAPI, Jinja2, pytest, bash 3.2. Only the standard library is added: `fcntl`, `smtplib`, `ssl`, `email`. `anthropic` and `openai` are already in `requirements.txt`.

**Spec:** `docs/superpowers/specs/2026-12-04-shareable-local-build-design.md`

## Global Constraints

- **Python:** 3.11 or 3.12 only. No new third-party dependencies.
- **Scripts:** `setup.sh` and `start.sh` run on macOS's built-in **bash 3.2**: no associative arrays, no `${var,,}`, no `mapfile`. They also run on Linux bash, using `xdg-open` where macOS uses `open`.
- **Store API:** every public function name and signature in `app/store.py` stays as it is today. Tests and callers patch `store.<name>`.
- **Hemant's copy must not change behaviour:** Supabase is used whenever both Supabase variables are set, profiles and resume PDFs render the same text as before, and his saved resume is kept.
- **Send safety stays untouched:** the approve-before-send gate, `daily_send_cap`, `MAX_SENDS_PER_RUN`, the 20–45 s pacing (`SEND_GAP_RANGE`) and the address check before each send all stay in front of both sending paths.
- **Secrets:** never printed back, and never passed as command-line arguments. Pass them on stdin.
- **Git:**
  - Work on branch `shareable-local-build`.
  - Commit after every task with a plain message. **Never add `Co-Authored-By` or any Claude attribution** (Hemant's rule for all his repos).
  - Never push.
- **Tests:** from the repo root, `.venv/bin/python -m pytest -q` passes after every task.

## Review Focus

1. **A corrupt or half-written data file.**
   - A table file that isn't valid JSON raises a clear error that names the file. It must never be treated as empty, because an empty table would lose the sent history and the same company could be emailed twice.
   - A broken *last* line in `jobs.jsonl` (a crash mid-append) is skipped.
   - Tested in Task 1.
2. **An App Password pasted the way Google displays it**, `abcd efgh ijkl mnop`, or with stray whitespace or quotes, still works. Tested in Task 5.
3. **`.env` values containing `=`, `#` or inner spaces** go through setup's writer and come back unchanged from `config`'s loader. Re-running setup never duplicates a key or overwrites a value that's already set. Tested in Task 7.
4. **A folder dragged into Terminal** (escaped spaces like `My\ Folder`, surrounding quotes, a trailing slash or space, a leading `~`) is still found by the older-copy import. Tested in Task 7.
5. **An uploaded CV that is `.docx` or has a non-ASCII filename** is attached with the right extension and a safe display name built from the candidate's name. Tested in Task 3b.

---

## Before Task 1

- [ ] `cd /Users/hemant/Desktop/personal/Project/CareerCompanion && git checkout -b shareable-local-build`
- [ ] Commit the spec and this plan:

```bash
git add docs/superpowers/specs/2026-12-04-shareable-local-build-design.md docs/superpowers/plans/2026-12-04-shareable-local-build.md
git commit -m "Add shareable local build design and plan"
```

---

### Task 1: Local JSON storage backend

**Files:**
- Modify: `app/config.py` (add `DATA_DIR`)
- Create: `app/store_local.py`
- Test: `tests/test_store_local.py`

**Interfaces:**
- **Produces:**
  - `config.DATA_DIR: Path`, which is `Path(os.environ.get("CAREER_DATA_DIR") or ROOT / "data")`.
  - `store_local.DB_DIR: Path`, which is `config.DATA_DIR / "db"`. Tests patch it.
  - `store_local` exposes **every public function that is in `app/store.py` today, with the same signatures and return shapes**, plus two new ones:
    - `get_contact(contact_id) -> dict | None`
    - `has_ats_companies() -> bool`

**Storage rules (these come from the spec and `supabase_schema.sql`):**
- **Files:** one JSON file per table under `DB_DIR`, shaped `{"next_id": int, "rows": [...]}`. The tables are `companies`, `contacts`, `drafts`, `runs` and `ats_companies`. Settings live in `settings.json`, a single object.
- **Jobs** go in `jobs.jsonl`, append-only, one row per line. Jobs are never updated. A new id is the highest id in the file plus 1.
- **Locking:** every public function runs inside `_lock()`.
  - It holds `fcntl.flock(LOCK_EX)` on `DB_DIR/".lock"`.
  - It is re-entrant within a thread, using a `threading.local` depth counter, so only the outermost call opens and locks the file.
  - Every call reads from disk. There is no cache.
- **Writes** go to a temp file in `DB_DIR`, then `os.replace`.
- **Defaults and missing columns:**
  - Every inserted row has every schema column; any column not supplied is `None`.
  - Supplied defaults: companies `outreach_state="new"`, plus `first_seen` and `last_updated` set to now. Contacts `verified=False`, `created_at` now. Drafts `status="pending_review"`, `created_at` now. Runs `status="running"`, `started_at` now, all counters 0. Jobs `first_seen` now.
  - Timestamps use the same format as `store._now()`: UTC ISO with `+00:00`.
- **Unique keys** are enforced, ignoring duplicates on insert: `companies.name`, `jobs.uid`, `contacts (company_id, email)` (a `None` email never conflicts), and `ats_companies (platform, slug)`.
- **Inserts:** `insert_jobs` and `insert_contacts` return only the rows they actually inserted.
- **Deletes:** `delete_contact` also deletes that contact's drafts, the same cascade as Postgres.
- **Settings:** the defaults are `{"id": 1, "sender_name": "", "sender_headline": "", "resume_summary": "", "tone_instructions": "", "daily_send_cap": 15, "auto_draft": True}`. `save_settings` merges into them.
- **Ordering matches the Supabase code:**
  - `companies_by_state`: `first_seen` ascending.
  - `list_companies`: `last_updated` descending.
  - `latest_job_for_company`: `first_seen` descending.
  - `draft_queue`: `created_at` descending.
  - `recent_runs`: `started_at` descending.
  - `all_jobs`: `id` descending.
  - Every other `all_*`: `id` ascending.
  - Returning full rows where Supabase selects only some columns is fine.
- **The `draft_queue` view** returns exactly the view's columns: `draft_id, subject, body, status, created_at, error, contact_name, contact_title, contact_email, persona, verified, linkedin_url, company_name, company_domain, job_title, job_url, role_category`.
- **Corrupt data:**
  - A table file that isn't valid JSON raises `RuntimeError(f"{path} is not valid JSON ({err}). Fix or restore it -- the app won't overwrite it.")`.
  - A malformed **final** line of `jobs.jsonl` is skipped with `log.warning`. A malformed line anywhere else raises the same kind of `RuntimeError`.

- [ ] **Step 1: Write the failing tests** in `tests/test_store_local.py`. An autouse fixture sets `store_local.DB_DIR = tmp_path / "db"`. Key tests:

```python
def test_upsert_company_inserts_then_updates():
    a = store_local.upsert_company("Acme", domain="acme.io")
    assert a["id"] == 1 and a["outreach_state"] == "new" and a["notes"] is None
    b = store_local.upsert_company("Acme", notes="hi")
    assert b["id"] == 1 and b["notes"] == "hi" and b["domain"] == "acme.io"

def test_insert_jobs_ignores_duplicate_uids():
    co = store_local.upsert_company("Acme")
    assert len(store_local.insert_jobs([{"uid": "a", "company_id": co["id"]}, {"uid": "b", "company_id": co["id"]}])) == 2
    new = store_local.insert_jobs([{"uid": "a", "company_id": co["id"]}, {"uid": "c", "company_id": co["id"]}])
    assert [j["uid"] for j in new] == ["c"] and new[0]["id"] == 3
    assert store_local.existing_job_uids(["a", "b", "c", "z"]) == {"a", "b", "c"}

def test_claim_is_exclusive_across_processes(tmp_path):
    # one approved draft; 4 spawned processes each call claim_draft_for_send(1) once
    # (each worker sets store_local.DB_DIR to the same dir first)
    assert sum(results) == 1

def test_corrupt_table_raises_clear_error():
    store_local.DB_DIR.mkdir(parents=True, exist_ok=True)
    (store_local.DB_DIR / "drafts.json").write_text("{not json")
    with pytest.raises(RuntimeError, match="drafts.json is not valid JSON"):
        store_local.get_draft(1)

def test_truncated_last_job_line_is_skipped():
    co = store_local.upsert_company("Acme")
    store_local.insert_jobs([{"uid": "a", "company_id": co["id"]}])
    with open(store_local.DB_DIR / "jobs.jsonl", "a") as f:
        f.write('{"id": 2, "uid": "b"')          # crash mid-append
    assert store_local.existing_job_uids(["a", "b"]) == {"a"}

def test_draft_queue_joins_and_filters():
    # company + contact(email "x@acme.io") + job(role_category "ai_ml", title "ML Intern") + draft
    row = store_local.draft_queue()[0]
    assert (row["contact_email"], row["company_name"], row["job_title"], row["role_category"]) == ("x@acme.io", "Acme", "ML Intern", "ai_ml")
    assert store_local.draft_queue(track="dev") == []
    assert set(row) == set(store_local.DRAFT_QUEUE_COLUMNS)  # module constant listing the view columns
```

Also, one line each:
- `claim_draft_for_send` returns the row the first time and `None` the second time.
- `update_draft_if_status` returns `None` when the status doesn't match.
- `approve_drafts([1, 2])` returns 1 when only draft 1 is `pending_review`, and sets `reviewed_at`.
- `sent_today_count` counts `sent` and `bounced` with today's `sent_at` and ignores yesterday's.
- `contacts_without_drafts` skips contacts with an empty email or an existing draft.
- `get_settings()` equals the defaults, and `save_settings({"daily_send_cap": 9})` changes only that key.
- `start_run`, `finish_run` and `recent_runs` round-trip, with `finished_at` set.
- `delete_contact` removes that contact's drafts.
- `upsert_ats_companies` skips a duplicate `(platform, slug)`, and `has_ats_companies()` goes from False to True.
- `company_tracks`, `count_drafts_by_status` and `count_drafts_by_track` give the same results as the Supabase code would for the same rows.
- `get_contact(id)` returns the row, or `None`.

- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_store_local.py -q`. Expected: it fails with `ModuleNotFoundError: app.store_local`.
- [ ] **Step 3:** Add `config.DATA_DIR` and implement `app/store_local.py` to the rules above.
- [ ] **Step 4:** Run `.venv/bin/python -m pytest -q`. Expected: everything passes.
- [ ] **Step 5:** Commit: `git add app/config.py app/store_local.py tests/test_store_local.py && git commit -m "Add a local JSON storage backend"`

---

### Task 2: Make Supabase optional (backend selection)

**Files:**
- Move: `app/store.py` → `app/store_supabase.py` with `git mv`, then add `get_contact` and `has_ats_companies` there.
- Create: a new `app/store.py` (the facade).
- Modify:
  - `app/config.py`
  - `app/sender.py:108-110`
  - `app/main.py` (the dashboard's Jinja global)
  - `app/templates/base.html` (footer)
  - `.env.example` (Supabase section)
  - `tests/test_bulk_approve.py:60-72`
  - `tests/test_store_retry.py`
  - `tests/test_mailcheck.py:160-175`
  - `tests/test_resume.py:100-106`
- Create: `tests/conftest.py`, `tests/test_store_backend.py`

**Interfaces:**
- **Consumes:** the `store_local` API from Task 1.
- **Produces:**
  - `config.storage_backend() -> str` returns `"supabase"` when both `SUPABASE_URL` (or `NEXT_PUBLIC_SUPABASE_URL`) and `SUPABASE_SERVICE_KEY` are set, and `"local"` when neither is. If only one is set, it raises `RuntimeError` naming the missing variable: `"SUPABASE_URL is set but SUPABASE_SERVICE_KEY is empty. Set both to use Supabase, or remove both to keep data in local files."` (and the mirror message when the other one is missing).
  - The `store` facade exposes every public function in `store_supabase`, plus `get_contact` and `has_ats_companies`. Each one delegates at call time to `store_supabase` or `store_local`, according to `config.storage_backend()`. Write an explicit `_PUBLIC` name list and generate the delegating functions in a loop, with `__name__` set on each.
  - `store.backend_label() -> str` returns `"Supabase"` or `"local files (data/db)"`.
  - `tests/conftest.py` has an autouse fixture that sets `config.SUPABASE_URL = ""`, `config.SUPABASE_SERVICE_KEY = ""` and `store_local.DB_DIR = tmp_path / "db"`. This stops tests from ever touching a real Supabase project, even when `.env` holds real keys.

- [ ] **Step 1:** Write the failing tests in `tests/test_store_backend.py`:
  - both set gives `"supabase"`;
  - neither set gives `"local"`;
  - only the URL set raises `RuntimeError` matching `"SUPABASE_SERVICE_KEY is empty"`;
  - with the local backend, `store.upsert_company("Acme")["id"] == 1` and `store.get_company(1)["name"] == "Acme"`;
  - `store.backend_label() == "local files (data/db)"`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_store_backend.py -q`. Expected: it fails because `storage_backend` is not defined.
- [ ] **Step 3:** Do the `git mv`, the facade, `config.storage_backend()` and the conftest.
  - In `app/sender.py`, replace the direct `store.db().table("contacts")…` query with `store.get_contact(draft["contact_id"])`.
  - Re-point the tests that faked `store.db`:
    - `test_bulk_approve`: patch `store_supabase.db`, and call `store_supabase.approve_drafts`.
    - `test_store_retry`: use `store_supabase._retryable` and `store_supabase._RETRY_BACKOFF`.
    - `test_mailcheck._approved_draft`: patch `store.get_contact` to `lambda _id: contact` instead of `store.db`.
    - `test_resume.test_resume_never_touches_supabase`: patch `store_supabase.db`.
  - Register `templates.env.globals["storage_label"] = store.backend_label` and show `Data: {{ storage_label() }}` in the `base.html` footer.
  - In `.env.example`, mark the Supabase block as **optional**: "leave both empty to keep data in local files under data/db".
- [ ] **Step 4:** Run `.venv/bin/python -m pytest -q`. Expected: everything passes.
- [ ] **Step 5:** Check it by hand. With the blank `.env`, run `.venv/bin/uvicorn app.main:app --port 8765`, then `curl -s localhost:8765/ | grep -c "local files"`, which should print ≥1 with no "Configuration missing" page. Then run `.venv/bin/python scripts/run_pipeline.py --fetch-only`, and `data/db/jobs.jsonl` should exist and not be empty. Stop the server.
- [ ] **Step 6:** Commit: `git add -A app tests .env.example && git commit -m "Make Supabase optional: local files when it isn't configured"`

---

### Task 3a: Move Hemant's personal data into `profile/`

**Files:**
- Move (`git mv`):
  - `candidate_memory.md` → `profile/candidate_memory.md`
  - `resume_assets/resume.json` → `profile/resume.json`
  - `resume_assets/resume_saved.json` → `profile/resume_saved.json`
  - `resume_assets/*.pdf` → `profile/resumes/`
  - `resume_assets/logos.png` → `profile/logos.png`
  - Also move `resume_assets/resume_saved.prev.json` with a plain `mv`, if it exists.
- Create: `profile/profile.json`
- Modify:
  - `app/config.py` (`PROFILE_DIR`)
  - `app/profiles.py` (rewrite: data comes from `profile.json`)
  - `app/resume.py:27-30`
  - `app/memory.py:21-22,70`
  - `app/resume_pdf.py:30`
  - `app/drafter.py:184`
  - `app/linkedin_outreach.py:318,345,446`
  - `app/sender.py:50`
  - `app/main.py:122,259`
  - `scripts/refresh_memory.py:20`
- Create: `tests/fixtures/profile/profile.json`, `tests/fixtures/profile/resume.json`, `tests/fixtures/profile/candidate_memory.md`
- Modify tests: `tests/conftest.py`, `tests/test_profiles.py`, `tests/test_resume.py`, `tests/test_memory.py`, `tests/test_drafter_grounding.py`, plus any other test that read `profiles.ALL_EMPLOYERS` or `profiles.NAME`.

**Interfaces:**
- **Produces:**
  - `config.PROFILE_DIR: Path`, which is `Path(os.environ.get("CAREER_PROFILE_DIR") or ROOT / "profile")`.
  - **The shape of `profile.json`:**

    ```json
    {"name": "...", "github_username": "...", "current_employer": "...",
     "other_employers": ["..."],
     "tracks": {"dev": {"headline": "...", "summary": "..."}, "ai_ml": {}, "data": {}, "robotics": {}, "startup": {}},
     "resume_files": {"dev": "profile/resumes/Resume-Dev.pdf"},
     "private_strings": ["..."]}
    ```

    The summaries are stored fully expanded. That is, the text `EXPERIENCE`/`EDUCATION` produce today is written out in each summary.
  - **In `app/profiles.py`** (every function reads `config.PROFILE_DIR` at call time):
    - `TRACKS = ["dev", "ai_ml", "data", "robotics", "startup"]`
    - `TRACK_LABELS` stays as it is
    - `load_profile() -> dict` returns `{}` when there is no file
    - `employers() -> list[str]` is current followed by others
    - `resume_files() -> dict[str, str]`
    - `github_username() -> str`
    - `candidate_name(settings: dict | None = None) -> str` uses the Settings `sender_name` if set, otherwise the profile name, otherwise `""`
    - `private_strings() -> list[str]` is the name, each name part of 4 or more characters, the employers, the GitHub username, and `profile["private_strings"]`, de-duplicated
    - `profile_for_category(category, settings=None) -> dict` keeps today's keys and behaviour whenever `profile.json` exists
  - **Removed:** `NAME`, `EDUCATION`, `EXPERIENCE`, `CURRENT_EMPLOYER`, `OTHER_EMPLOYERS`, `ALL_EMPLOYERS`, `PROFILES`, `RESUME_FILES` and `memory.GITHUB_USERNAME`.
  - **Other path changes:**
    - `resume.SEED_FILE`, `SAVED_FILE` and `PREVIOUS_FILE` live under `config.PROFILE_DIR`.
    - `resume.TRACKS = profiles.TRACKS`.
    - `memory.MEMORY_FILE = config.PROFILE_DIR / "candidate_memory.md"`.
    - `resume_pdf.LOGO_FILE = config.PROFILE_DIR / "logos.png"`.
    - `memory.sync_github(username=None, limit=20)`: when `username` is None it uses `profiles.github_username()`. If that is empty too, it returns a message saying no GitHub username is set and changes nothing.
  - **Test fixtures:** the top of `tests/conftest.py` sets `os.environ["CAREER_PROFILE_DIR"] = str(Path(__file__).parent / "fixtures" / "profile")` **before** any `app` import. The fixture is a fictional person:
    - name "Asha Verma";
    - employers "Northwind Labs" and "Brightfield Analytics";
    - GitHub `asha-builds`;
    - `resume.json` has the same structure as the real seed, with made-up content.

- [ ] **Step 1: Record a baseline before moving anything.** For each of the five tracks, save the text of `resume.render_track_pdf(track)` (extracted with `pypdf`), plus `json.dumps(profiles.profile_for_category(t, {}), sort_keys=True)`, into `/private/tmp/claude-501/s/707288254824/scratchpad/profile_baseline.json`.
- [ ] **Step 2: Write the failing tests.**
  - In `tests/test_profiles.py`:
    - `test_fixture_profile_loads`: `candidate_name() == "Asha Verma"` and `employers() == ["Northwind Labs", "Brightfield Analytics"]`.
    - `test_every_track_has_profile`: `set(load_profile()["tracks"]) == set(TRACKS)`.
    - `test_owner_resume_files_exist`: skips unless `ROOT/"profile"/"profile.json"` exists; otherwise every `resume_files()` path is a file.
  - In `tests/test_resume.py`, `"Hemant Yadav"` becomes `"Asha Verma"` and `"Hemant K Yadav"` becomes `"Asha K Verma"`.
  - In `tests/test_memory.py`, `test_real_memory_file_exists_and_loads` becomes `test_profile_memory_file_loads`, which asserts `"Asha"` is in the text. Add `test_owner_memory_file_loads`, which skips unless `ROOT/profile/candidate_memory.md` exists.
  - In `tests/test_drafter_grounding.py`, the sign-off `"Hemant"` becomes `"Asha"`.
- [ ] **Step 3:** Run `.venv/bin/python -m pytest -q`. Expected: the new and changed tests fail.
- [ ] **Step 4:** Do the moves, write `profile/profile.json` from today's constants, rewrite `profiles.py`, and update every caller listed under Files. `private_strings` in Hemant's `profile.json` must include: "Hemant", "Yadav", "hk2166", "InboxKit", "GPU.NET", "MA Studio", "Newton School", "ADYPU", his phone number (from `resume.json`), every email address and URL in `resume.json` and `candidate_memory.md`, and the `/Users/hemant` path.
- [ ] **Step 5:** Run `.venv/bin/python -m pytest -q`. Expected: everything passes.
- [ ] **Step 6: Check that Hemant's copy is unchanged.** With `CAREER_PROFILE_DIR` unset, run the same extraction as Step 1 and diff it against the baseline. Expected: identical.
- [ ] **Step 7:** Commit: `git add -A && git commit -m "Move personal profile data out of the code into profile/"`

---

### Task 3b: A fresh copy runs from Settings and an uploaded CV

**Files:**
- Modify:
  - `app/profiles.py`
  - `app/resume.py` (`load`)
  - `app/sender.py` (`_resume_attachment`, `send_draft`)
  - `app/pipeline.py` (drafting step, around line 99)
  - `app/main.py` (dashboard `profile_set`, `/settings/upload-cv`, drafts page context)
  - `app/templates/dashboard.html`
  - `app/templates/drafts.html:113`
- Create: `app/resume_template.json`, `tests/test_fresh_copy.py`

**Interfaces:**
- **Consumes:** the `profiles` API from Task 3a.
- **Produces:**
  - `profiles.has_profile(settings: dict) -> bool` is true when `profile.json` exists, or when Settings has a non-empty `sender_name` **and** `resume_summary`.
  - **`profiles.profile_for_category` without `profile.json`:** `name`, `headline` and `resume_summary` come from the Settings fields `sender_name`, `sender_headline` and `resume_summary`. `extra_notes` is `""`, `tone_instructions` comes from Settings, and `resume_file` is `""`.
  - `profiles.save_uploaded_cv(raw: bytes, filename: str) -> Path` writes `config.PROFILE_DIR / f"cv{ext}"`, where `ext` is the lowercase `.pdf`, `.docx` or `.txt` from the filename. It removes any other `cv.*` first and creates the folder if needed.
  - `profiles.uploaded_cv() -> Path | None`.
  - `resume.TEMPLATE_FILE = ROOT / "app" / "resume_template.json"`, an empty skeleton that `normalize` accepts, with `name == ""`.
  - `resume.load() -> (data, source)`, where source is `"saved"`, `"seed"` or `"template"`, checked in that order.
  - `sender._resume_attachment(draft) -> tuple[bytes, str] | None`:
    - when the resume source is `saved` or `seed`, it behaves as today;
    - when it is `template` and a CV was uploaded, it returns `(cv bytes, f"{safe}_Resume{ext}")`, where `safe = re.sub(r"\W+", "_", candidate_name(settings)).strip("_") or "My"`;
    - otherwise it returns `None`.
  - **Sending with no resume:** when `_resume_attachment` returns `None`, `send_draft` puts the claim back to `"approved"` and returns `(False, "no resume to attach: upload your CV in Settings or save one on the Resume page")`. The email is not sent.
  - **Drafting with no profile:** when `has_profile(settings)` is false, the pipeline's drafting step logs `"Skipping drafting: set up your profile first (Settings -> upload your CV)."` and creates no drafts.
  - **CV upload:** `/settings/upload-cv` calls `profiles.save_uploaded_cv` before it parses. The notice text adds: "Your CV file is kept and attached to your emails."
  - **Dashboard:** `profile_set = profiles.has_profile(settings)`. When it is false, a top banner reads "Start here: upload your CV in Settings" and links to `/settings`.
  - **Drafts page:** the "Attaches on send:" line uses `profiles.attachment_label() -> str`. It returns:
    - `"your Resume page PDF for this track"` when the resume source is `saved` or `seed`;
    - `f"your uploaded CV ({path.name})"` when a CV was uploaded;
    - otherwise `"nothing yet: upload your CV in Settings"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_fresh_copy.py`. A `fresh` fixture points `config.PROFILE_DIR`, `resume.SEED_FILE`, `resume.SAVED_FILE`, `resume.PREVIOUS_FILE` and `memory.MEMORY_FILE` at an empty `tmp_path / "profile"`.

```python
def test_attachment_uses_uploaded_docx_with_unicode_name(fresh, monkeypatch):
    monkeypatch.setattr(store, "get_settings", lambda: {"sender_name": "Zoë Ångström"})
    profiles.save_uploaded_cv(b"DOCXBYTES", "Résumé final.DOCX")
    data, name = sender._resume_attachment({"job_id": None})
    assert data == b"DOCXBYTES" and name == "Zoë_Ångström_Resume.docx"
```

Also:
- `test_has_profile_needs_name_and_summary`: false with `{}`, false with only a name, true with both.
- `test_profile_for_category_uses_settings_without_profile_file`.
- `test_resume_load_falls_back_to_template`: source is `"template"` and `data["name"] == ""`.
- `test_send_blocked_without_resume`: `gmail_client.send_email` is never called, the last update is `{"status": "approved"}`, and the detail contains `"no resume to attach"`.
- `test_pipeline_skips_drafting_without_profile`: `drafter` is never called and the log contains `"set up your profile first"`.
- `test_upload_replaces_previous_cv`: uploading `.pdf` and then `.txt` leaves only `cv.txt`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_fresh_copy.py -q`. Expected: it fails.
- [ ] **Step 3:** Implement the interfaces above.
- [ ] **Step 4:** Run `.venv/bin/python -m pytest -q`. Expected: everything passes.
- [ ] **Step 5:** Commit: `git add -A && git commit -m "Run from Settings and an uploaded CV when no profile exists"`

---

### Task 3c: Scrub personal details and test the zip contents

**Files:**
- Create: `.gitattributes`, `tests/test_zip_contents.py`
- Modify:
  - `tests/test_sender_guard.py` (phone number)
  - `tests/test_guard.py` (LinkedIn and personal-site URLs)
  - `app/templates/settings.html` ("Hemant Yadav" placeholder becomes "Your Name")
  - `app/templates/drafts.html`
  - comments and docstrings in `app/guard.py`, `scraper/keywords.py`, `app/profiles.py` and `app/sender.py`
  - `start.sh`, `SETUP.md` and `README.md` (`/Users/hemant/...` paths)
  - any other file the new test flags
  - `README.md` gets a new "Sharing a copy" section

**Interfaces:**
- **Consumes:** `profiles.private_strings()` from Task 3a.
- **`.gitattributes`** contains exactly:

```
/profile/** export-ignore
/clientscout/** export-ignore
/docs/superpowers/** export-ignore
/.vscode/** export-ignore
/render.yaml export-ignore
```

- [ ] **Step 1: Write the test** `tests/test_zip_contents.py::test_shipped_files_carry_nothing_personal`.
  - Skip unless `ROOT/".git"` and `ROOT/"profile"/"profile.json"` both exist. Patch `config.PROFILE_DIR = ROOT / "profile"` for this test only.
  - Build the shipped list from `git ls-files --cached --others --exclude-standard -z`, minus the files where `git check-attr export-ignore` reports `set`.
  - Assert that no shipped path starts with `.env`, `data/`, `client_secret`, `profile/`, `clientscout/` or `resume_assets/`, and that no shipped path ends with `.pdf`.
  - For each shipped file, assert that its lowercased bytes contain none of the lowercased `private_strings()`. On failure, list `"path: string"` for every hit.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_zip_contents.py -q`. Expected: it fails, listing every personal string still in shipped files.
- [ ] **Step 3:** Add `.gitattributes` and scrub every file the test lists. Replace a personal detail with a neutral one ("Your Name", "Northwind Labs", `example.com`). Don't delete the test case that used it.
- [ ] **Step 4:** Add the "Sharing a copy" section to `README.md`. Commit first, because uncommitted changes aren't included, then run `git archive --format=zip --prefix=CareerCompanion/ -o ../CareerCompanion.zip HEAD`.
- [ ] **Step 5:** Run `.venv/bin/python -m pytest -q`. Expected: everything passes.
- [ ] **Step 6:** Commit: `git add -A && git commit -m "Keep personal details out of the shared zip"`
- [ ] **Step 7: Check the fresh copy end to end.**
  - Run `git archive --format=zip --prefix=CareerCompanion/ -o /private/tmp/claude-501/s/707288254824/scratchpad/cc.zip HEAD`, then `cd` into that scratchpad folder, `unzip -q cc.zip`, and run `unzip -l cc.zip | grep -E "profile/|clientscout|\.pdf$"`. Expected: no output.
  - Run `cd CareerCompanion && /opt/homebrew/bin/python3.12 -m venv .venv && .venv/bin/pip install -q -r requirements.txt && .venv/bin/python -m pytest -q`. Expected: everything passes, and the zip-content test is skipped.

---

### Task 4: AI provider fallback chain

**Files:**
- Modify: `app/config.py`, `app/llm.py`, `app/drafter.py:215`, `app/linkedin_outreach.py:481`, `.env.example` (AI section)
- Test: `tests/test_llm.py` (existing tests keep passing; add new ones)

**Interfaces:**
- **New config values:** `config.OPENAI_API_KEY` and `config.OPENAI_MODEL`, plus `config.LLM_ORDER: list[str]`, read from `LLM_ORDER`, which defaults to `"anthropic,openai,deepseek"` and is lowercased and stripped.
- **In `app/llm.py`:**
  - `class LLMRefusal(RuntimeError)`
  - `class _ProviderFailed(RuntimeError)`, internal: "another provider may succeed"
  - `providers() -> list[str]`: the names from `LLM_ORDER` that have a key, with unknown names ignored
  - `active_model() -> str`: the model of `providers()[0]`, or `"no AI key set"`
  - `last_model() -> str`: a thread-local value holding the model that produced this thread's last successful `complete_structured`
  - `complete_structured(...)` keeps its signature and tries `providers()` in order
  - `_anthropic_structured(system, messages, schema, max_tokens)`
  - `_openai_compatible_structured(provider, system, messages, schema, max_tokens, temperature)`, where `provider` is `"openai"` or `"deepseek"`
- **How failures are classified:**
  - **Move on to the next provider (`_ProviderFailed`):**
    - Anthropic, once every key has failed in a way another key could fix: statuses 401, 402, 403, 404, 429 or ≥500, network errors, or "credit balance".
    - `max_tokens` cut-off, or no parsed output.
    - From OpenAI or DeepSeek: those same statuses, a connection error, or malformed JSON or validation.
  - **Raise straight away, with no fallback:**
    - a refusal (`LLMRefusal`): Claude's `stop_reason == "refusal"`, or OpenAI/DeepSeek `finish_reason == "content_filter"`;
    - any other 4xx, which is the request's own fault, as a `RuntimeError`.
  - **When every provider fails:** `RuntimeError("All AI providers failed -- anthropic: ...; openai: ...")`.
  - **When there are no keys:** `RuntimeError("No AI key set: add ANTHROPIC_API_KEY, OPENAI_API_KEY or DEEPSEEK_API_KEY to .env (run ./setup.sh).")`
- **The two OpenAI-compatible calls differ:** the OpenAI path sends `max_completion_tokens` and no `temperature`. The DeepSeek path keeps `max_tokens` and `temperature` exactly as it does today.

- [ ] **Step 1: Confirm the model IDs.** Load the `claude-api` skill and set the default for `ANTHROPIC_MODEL` to the current Opus model ID it lists. Check that `claude-opus-5` still works, or replace it. Look up OpenAI's current recommended cost-efficient chat model on platform.openai.com/docs/models and use it as the default for `OPENAI_MODEL`. Write both into `config.py` and `.env.example`.
- [ ] **Step 2: Write the failing tests.** Fake providers by monkeypatching `llm._anthropic_structured` and `llm._openai_compatible_structured`. `keys`, `raises`, `must_not_be_called` and the `Out` model are small helpers defined in the test file.

```python
def test_falls_back_to_next_provider(monkeypatch):
    keys(monkeypatch, anthropic="a", openai="o")
    monkeypatch.setattr(llm, "_anthropic_structured", raises(llm._ProviderFailed("error 529: overloaded")))
    monkeypatch.setattr(llm, "_openai_compatible_structured", lambda p, *a, **k: Out(x=1))
    assert llm.complete_structured(system="s", messages=[], schema=Out).x == 1
    assert llm.last_model() == config.OPENAI_MODEL

def test_refusal_does_not_fall_through(monkeypatch):
    keys(monkeypatch, anthropic="a", openai="o")
    monkeypatch.setattr(llm, "_anthropic_structured", raises(llm.LLMRefusal("declined")))
    monkeypatch.setattr(llm, "_openai_compatible_structured", must_not_be_called)
    with pytest.raises(llm.LLMRefusal):
        llm.complete_structured(system="s", messages=[], schema=Out)
```

Also:
- `test_order_follows_LLM_ORDER_and_skips_missing_keys`: with `LLM_ORDER=["deepseek", "anthropic"]` and keys for anthropic and deepseek, `providers() == ["deepseek", "anthropic"]`.
- `test_all_failing_names_each_provider`.
- `test_no_keys_message`.
- `test_openai_sends_max_completion_tokens_not_temperature`: a fake `OpenAI` client captures the kwargs.
- `test_bad_request_does_not_fall_through`: a 400 from Anthropic raises `RuntimeError`, and openai is not called.
- [ ] **Step 3:** Run `.venv/bin/python -m pytest tests/test_llm.py -q`. Expected: the new tests fail.
- [ ] **Step 4:** Implement it.
  - Keep the existing multi-key rotation inside `_anthropic_structured`.
  - The existing `test_llm.py` tests should still pass. Adjust only those that asserted "DeepSeek only when there's no Anthropic key".
  - Drafts and LinkedIn messages store `llm.last_model()` instead of `llm.active_model()`.
- [ ] **Step 5:** Run `.venv/bin/python -m pytest -q`. Expected: everything passes.
- [ ] **Step 6:** Commit: `git add -A && git commit -m "Fall back across Claude, OpenAI and DeepSeek"`

---

### Task 5: Gmail App Password sending

**Files:**
- Modify: `app/config.py`, `app/gmail_client.py`, `app/sender.py`, `app/main.py:84-86` (dashboard check), `.env.example` (Gmail section)
- Test: `tests/test_gmail_smtp.py`

**Interfaces:**
- **Config:** `config.clean_app_password(raw: str) -> str` removes all whitespace and surrounding quotes. `config.GMAIL_APP_PASSWORD = clean_app_password(os.environ.get("GMAIL_APP_PASSWORD", ""))`.
- **Choosing the method:** `gmail_client.method() -> str | None`:
  - `"oauth"` when all three `GOOGLE_*` values are set;
  - otherwise `"app_password"` when `GMAIL_APP_PASSWORD` and `SENDER_EMAIL` are set;
  - otherwise `None`.
- **New error type:** `gmail_client.DailyLimitReached(RuntimeError)`.
- **`gmail_client.send_email(...)`** keeps its signature.
  - It builds the message once, then dispatches. `method() is None` raises `RuntimeError("Gmail is not set up: run ./setup.sh")`.
  - Over SMTP it connects to `smtplib.SMTP("smtp.gmail.com", 587, timeout=30)`, then `starttls(context=ssl.create_default_context())`, `login(SENDER_EMAIL, GMAIL_APP_PASSWORD)` and `send_message(msg)`.
  - Over SMTP it sets `msg["Message-ID"] = email.utils.make_msgid(domain=<sender domain>)` and returns that value.
- **SMTP errors are translated:**
  - `SMTPAuthenticationError` becomes a `RuntimeError` whose text contains "2-Step Verification", "https://myaccount.google.com/apppasswords" and "Workspace admin". It explains that the app password must be created again, or that the advanced Google Cloud route is needed if your admin has turned app passwords off.
  - An `SMTPResponseException` with code 550 whose message contains `5.4.5` or "daily" (case-insensitive) becomes `DailyLimitReached`.
  - Any other `smtplib.SMTPException` or `OSError` becomes `RuntimeError(f"Gmail SMTP error: {e}")`.
- **`gmail_client.check_connection() -> (bool, str)`:**
  - with no method: `(False, "not set up")`;
  - with OAuth: as today, with detail `f"{SENDER_EMAIL} (Google Cloud)"`;
  - with an app password: it logs in and quits, giving `(True, f"{SENDER_EMAIL} (app password)")`.
- **Daily limit while sending:** `sender.DAILY_LIMIT_DETAIL = "Gmail's daily sending limit reached -- the rest stay approved; try again tomorrow"`.
  - `send_draft` catches `DailyLimitReached`, puts the draft back to `"approved"` and returns `(False, DAILY_LIMIT_DETAIL)`.
  - `send_approved_batch` stops the loop when it sees that detail.
- **Dashboard:** it calls `check_connection()` when `gmail_client.method()` is set, not only when `GOOGLE_REFRESH_TOKEN` is.

- [ ] **Step 1: Write the failing tests** with a fake `SMTP` class patched over `gmail_client.smtplib.SMTP`.
  - `test_app_password_as_google_shows_it`: `clean_app_password(' "abcd efgh ijkl mnop" ') == "abcdefghijklmnop"`.
  - `test_method_prefers_oauth`, and `test_method_app_password`.
  - `test_smtp_send`: the fake records `starttls`, then `login("me@gmail.com", "abcdefghijklmnop")`, then `send_message`. The return value equals `sent_msg["Message-ID"]`, and the message has the attachment `"Asha_Verma_Resume.pdf"`.
  - `test_auth_failure_explains_fix`: a fake `login` raises `SMTPAuthenticationError(535, b"5.7.8")`, and the message contains `"apppasswords"`.
  - `test_daily_limit`: `send_message` raises `SMTPDataError(550, b"5.4.5 Daily user sending limit exceeded")`, which gives `DailyLimitReached`.
  - `test_batch_stops_on_daily_limit`: three approved drafts, `SEND_GAP_RANGE = (0, 0)`, and the second send raises `DailyLimitReached`. The result has `sent == 1`, `send_email` was called exactly twice, and draft 2's last update is `{"status": "approved"}`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_gmail_smtp.py -q`. Expected: it fails.
- [ ] **Step 3:** Implement it. In `.env.example`, the Gmail section leads with `SENDER_EMAIL` + `GMAIL_APP_PASSWORD` (2-Step Verification, then myaccount.google.com/apppasswords), and the `GOOGLE_*` block is moved under "Advanced (optional): Google Cloud OAuth".
- [ ] **Step 4:** Run `.venv/bin/python -m pytest -q`. Expected: everything passes.
- [ ] **Step 5:** Commit: `git add -A && git commit -m "Send through Gmail with an App Password by default"`

---

### Task 6: Starter list of job boards

**Files:**
- Create: `scripts/export_ats_companies.py`, `app/starter.py`, `starter/ats_companies.csv`, `tests/test_starter.py`
- Modify: `app/pipeline.py` (start of `run`, before the fetch step)

**Interfaces:**
- **Consumes:** `store.has_ats_companies()` and `store.upsert_ats_companies(rows)` from Task 2.
- **Produces:**
  - `starter.STARTER_FILE = ROOT / "starter" / "ats_companies.csv"`, with header `company_name,platform,slug`.
  - `starter.load_starter_boards() -> list[dict]`, which returns `[]` when the file is missing.
  - `starter.seed_ats_companies_if_empty(log=lambda m: None) -> int`. It loads the starter rows only when `store.has_ats_companies()` is false, and returns how many it loaded.
  - The pipeline logs `"Loaded {n} starter job boards"` when `n > 0`.
- **`scripts/export_ats_companies.py`:**
  - It exits with a message unless `config.storage_backend() == "supabase"`.
  - It reads every row with `store_supabase._select_all("ats_companies", "company_name,platform,slug", order="id")`.
  - It writes the CSV sorted by `(platform, slug)` and prints the count.

- [ ] **Step 1: Write the failing tests.**
  - `test_seeds_when_empty`: a three-row starter file in `tmp_path` gives 3, and `len(store.get_ats_companies()) == 3`. A second call gives 0.
  - `test_skips_when_boards_exist`.
  - `test_missing_file_seeds_nothing`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_starter.py -q`. Expected: it fails.
- [ ] **Step 3:** Implement `app/starter.py`, the export script and the pipeline call. Commit `starter/ats_companies.csv` with only its header row for now.
- [ ] **Step 4:** Run `.venv/bin/python -m pytest -q`. Expected: everything passes.
- [ ] **Step 5:** Commit: `git add -A && git commit -m "Ship a starter list of company job boards"`
- [ ] **Step 6 (HUMAN STEP, needs Hemant):** Hemant puts `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` into `.env`. Then run `.venv/bin/python scripts/export_ats_companies.py`. Expected: around 7.7k rows written. Check that the CSV holds only `company_name,platform,slug` columns, then commit: `git add starter/ats_companies.csv && git commit -m "Export the job-board list to the starter file"`. If the Supabase project no longer exists, skip this step, leave the CSV with only its header, and mention it in the README (Task 7).

---

### Task 7: `setup.sh`, helpers, `start.sh` and docs

**Files:**
- Create: `setup.sh` (executable), `scripts/envfile.py`, `scripts/check_gmail.py`, `tests/test_envfile.py`, `tests/test_setup_script.py`
- Modify:
  - `app/config.py` (split out `parse_env_text`)
  - `scripts/gmail_auth.py` (`--write-env`)
  - `start.sh`
  - `SETUP.md` (rewrite)
  - `README.md` (quick start)
  - `.env.example` (top comment points to `./setup.sh`)

**Interfaces:**
- **`config.parse_env_text(text: str) -> dict[str, str]`** follows today's rules: skip blank lines and lines starting with `#`, split at the first `=`, then strip whitespace and quotes. `_load_env_file` uses it.
- **`scripts/envfile.py`:**
  - `set_value(path: Path, key: str, value: str) -> None` replaces an existing `KEY=` line in place, or appends one, and leaves every other line and comment untouched.
  - If `path` is missing, it is first copied from `.env.example`.
  - A value containing a newline raises `ValueError`.
  - `get_value(path, key) -> str`.
  - **Command line:** `python scripts/envfile.py get KEY` prints the value, and `python scripts/envfile.py set KEY` reads the value from **stdin**. Both work on `ROOT/.env`.
- **`scripts/check_gmail.py`** prints `ok: <detail>` and exits 0, or prints `error: <detail>` and exits 1, using `gmail_client.check_connection()`.
- **`scripts/gmail_auth.py client_secret.json --write-env`** saves the three `GOOGLE_*` values through `envfile.set_value` and prints `Saved GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN to .env`. It never prints the secrets themselves.
- **`setup.sh`:**
  - All logic sits in functions. The script ends with `if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi`, so tests can `source` it.
  - **Helpers:** `say`, `ask VAR "prompt"`, `ask_secret VAR "prompt"` (`read -r -s`), `open_url URL` (`open`, `xdg-open`, or just print), `env_get KEY`, `env_set KEY VALUE` (piped to `envfile.py set` on stdin), and `normalize_path RAW`.
  - `normalize_path RAW` prints the cleaned path: it trims whitespace, removes one pair of surrounding `'` or `"`, turns `\<char>` into `<char>`, expands a leading `~` to `$HOME`, and drops a trailing `/`.
  - **The steps match the spec's sketch:**
    - **0, older copy:** copies `.env`, `data/`, `profile/`, `client_secret*.json` and `.linkedin_profile/` when they're missing here. If one already exists, it asks "Replace yours? [y/N]".
    - **1, Python:** tries, in order, `python3.12`, `python3.11`, `/opt/homebrew/bin/python3.12`, `/opt/homebrew/bin/python3.11`, `/usr/local/bin/python3.12`, `/usr/local/bin/python3.11` and `python3`, accepting only 3.11 or 3.12. On a Mac with Homebrew it offers `brew install python@3.12`. Otherwise it prints the install command (`sudo apt install python3.12 python3.12-venv` on Debian/Ubuntu) and exits 1.
    - **2, packages:** creates `.venv` if it's missing and installs `requirements.txt` quietly.
    - **3, AI keys:** asks for `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and `DEEPSEEK_API_KEY`, each skippable with Enter, with each provider's key page URL. It requires at least one.
    - **4, storage:** asks "Use Supabase? [y/N]". If yes, it asks for the URL and the service key, then opens `https://supabase.com/dashboard/project/<ref>/sql/new` and tells the user to paste `supabase_schema.sql` and click Run.
    - **5, contacts:** asks for `ENRICH_API_KEY`, warning when it's skipped that nothing can be sent without it, and `PROSPEO_API_KEY` (optional).
    - **6, Gmail:** asks for `SENDER_EMAIL`. If `check_gmail.py` already passes, it skips. Otherwise it offers `[1] App password (recommended)` and `[2] Google Cloud (advanced)`.
      - **Option 1:** opens `https://myaccount.google.com/signinoptions/twosv` and `https://myaccount.google.com/apppasswords`, then reads the password hidden, saves it, runs `check_gmail.py`, and offers to retry on failure.
      - **Option 2:** if there's an active `gcloud` account, it runs `gcloud projects create cc-mail-$(date +%s)` and `gcloud services enable gmail.googleapis.com --project <id>`. Otherwise it opens the console's project-create page and the Gmail API page. It then prints the click-by-click steps for `https://console.cloud.google.com/auth/branding`, the audience page (External, add yourself as a test user, then **Publish**) and `https://console.cloud.google.com/auth/clients` (Desktop app, Download JSON). It checks `~/Downloads/client_secret*.json` every 2 seconds for up to 10 minutes, moves the file into the project, and runs `gmail_auth.py --write-env` and then `check_gmail.py`.
    - **7, LinkedIn (optional):** asks "[y/N]". If yes, it runs `pip install playwright==1.64.0` and `python -m playwright install chromium`.
    - **Done:** prints `./start.sh`, then "upload your CV in Settings".
- **`start.sh`:**
  - When `.venv` is missing, it prints "Run ./setup.sh first." and exits 1.
  - It no longer has a hardcoded Python path or `/Users/...` comments.
  - It opens the browser with `open`, or `xdg-open` on Linux.

- [ ] **Step 1: Write the failing tests.**
  - In `tests/test_envfile.py`:
    - `test_round_trip_tricky_values`: for each of `"a=b#c"`, `"p@ss word"` and `"sk-ant-xyz"`, `set_value` followed by `config.parse_env_text(path.read_text())[KEY]` returns the same value.
    - `test_set_twice_keeps_one_line`.
    - `test_preserves_comments_and_other_keys`.
    - `test_creates_from_example_when_missing`.
    - `test_rejects_newline`.
    - `test_cli_set_reads_stdin`: `subprocess` with `input="secret\n"` ends with the value `"secret"`, and the secret is not in argv.
  - In `tests/test_setup_script.py`:
    - `test_syntax`: `bash -n setup.sh` and `bash -n start.sh` both return 0. Also run them under `/bin/bash` (bash 3.2 on macOS) when it exists.
    - `test_normalize_path`, parametrized. It runs `bash -c 'source ./setup.sh; normalize_path "$1"' _ RAW` and checks these cases:
      - `'/Users/x/My\ Folder/'` gives `/Users/x/My Folder`;
      - `"'/tmp/a b'"` gives `/tmp/a b`;
      - `'"/tmp/a b" '` gives `/tmp/a b`;
      - `'~/x'` gives `f"{Path.home()}/x"`.
    - `test_shellcheck_clean`: skipped unless `shellcheck` is on PATH; otherwise `shellcheck setup.sh start.sh` returns 0.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_envfile.py tests/test_setup_script.py -q`. Expected: it fails.
- [ ] **Step 3:** Implement `parse_env_text`, `envfile.py`, `check_gmail.py`, `gmail_auth.py --write-env`, `setup.sh` (then `chmod +x setup.sh`) and `start.sh`.
- [ ] **Step 4: Docs.**
  - Rewrite `SETUP.md` around `./setup.sh`. Give one short section per step covering what it asks for and where to get it, keep the manual `.env` route as a fallback, and update the troubleshooting table: app password rejected, daily limit, the one-Supabase-variable error, "Start here: upload your CV". Render deployment becomes a short optional note.
  - Change the README quick start to `./setup.sh` followed by `./start.sh`.
  - If Task 6 Step 6 was skipped, the README says the starter job-board list is empty and points to `scripts/add_ats_companies.py`.
- [ ] **Step 5:** Run `.venv/bin/python -m pytest -q`. Expected: everything passes, including `test_zip_contents`.
- [ ] **Step 6: Run the fresh copy end to end.**
  - Commit, then build the zip into the scratchpad and unzip it, as in Task 3c Step 7.
  - In the unzipped folder, run `printf '\n' | ./setup.sh`. Expected: it gets through step 0, creates `.venv` in step 1–2, then stops at step 3 asking for an AI key. A human finishes the run.
  - Run `.venv/bin/uvicorn app.main:app --port 8766`. Expected: the dashboard shows "Start here: upload your CV in Settings" and the footer shows "local files (data/db)". Stop the server.
- [ ] **Step 7:** Commit: `git add -A && git commit -m "Add setup.sh and rewrite setup docs around it"`

---

## After the last task

Request the final whole-branch review. Then hand back to Hemant with three things: the branch name, the HUMAN STEP still open in Task 6 if there is one, and the command that builds the zip. Do not push.
