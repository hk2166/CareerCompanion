"""Environment configuration. Dashboard credentials live in the OS keyring --
never hardcode a key here, this is a git repo."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# CAREER_ENV_FILE points the loader (and scripts/envfile.py) somewhere else;
# only the tests use it.
ENV_FILE = Path(os.environ.get("CAREER_ENV_FILE") or ROOT / ".env")


def parse_env_text(text):
    """KEY=value lines -> dict. Blank lines and lines starting with # are
    skipped; the line splits at its first '=', then the key and value lose
    surrounding whitespace and the value its surrounding quotes. A key that
    appears twice keeps its first value, as the loader always has."""
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    return values


def _load_env_file():
    """Minimal .env loader so `python -m app.main` works locally without
    extra tooling. A variable already exported in the shell wins over .env.
    Only supported app settings are consumed by this process."""
    if not ENV_FILE.exists():
        return
    for key, value in parse_env_text(ENV_FILE.read_text(encoding="utf-8")).items():
        if not key.startswith(("SUPABASE_", "NEXT_PUBLIC_SUPABASE_", "ADMIN_", "APP_SECRET_KEY")):
            os.environ.setdefault(key, value)


def _env_file_mtime():
    try:
        return ENV_FILE.stat().st_mtime
    except OSError:
        return None


_load_env_file()
_ENV_MTIME_AT_START = _env_file_mtime()


def env_changed_since_start():
    """True when .env was edited after this process read it. Settings come
    from the environment once, at startup (the app never writes .env), so
    the edit only takes effect after a restart."""
    now = _env_file_mtime()
    return now is not None and now != _ENV_MTIME_AT_START

# The candidate's own files (profile.json, resume, memory, CV PDFs).
PROFILE_DIR = Path(os.environ.get("CAREER_PROFILE_DIR") or ROOT / "profile")

# Local application state, including the JSON database.
DATA_DIR = Path(os.environ.get("CAREER_DATA_DIR") or ROOT / "data")


# Local files are the only datastore. Legacy keys must never select another backend.
def storage_backend():
    return "local"


# --- AI providers (app/llm.py tries them in LLM_ORDER, skipping any without a key)
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-opus-5-5").strip()

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-6-luna").strip()

LLM_ORDER = [p.strip() for p in os.environ.get(
    "LLM_ORDER", "anthropic,openai,deepseek").lower().split(",") if p.strip()]

# --- DeepSeek (drafting fallback) ------------------------------------------
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip()
DEEPSEEK_BASE_URL = "https://api.deepseek.com"

# --- Enrichment providers -------------------------------------------------
APOLLO_API_KEY = os.environ.get("APOLLO_API_KEY", "").strip()
HUNTER_API_KEY = os.environ.get("HUNTER_API_KEY", "").strip()
BOUNCER_API_KEY = os.environ.get("BOUNCER_API_KEY", "").strip()
ENRICH_API_KEY = os.environ.get("ENRICH_API_KEY", "").strip()
PROSPEO_API_KEY = os.environ.get("PROSPEO_API_KEY", "").strip()

# --- Gmail ----------------------------------------------------------------
def clean_app_password(raw):
    """Google shows an App Password as 'abcd efgh ijkl mnop'; pasted values
    may also carry quotes or stray whitespace. Returns the bare 16 chars."""
    return "".join((raw or "").split()).strip("\"'")


GMAIL_APP_PASSWORD = clean_app_password(os.environ.get("GMAIL_APP_PASSWORD", ""))
# Advanced (optional): Google Cloud OAuth
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REFRESH_TOKEN = os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip()
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "").strip()

# --- Targeting ------------------------------------------------------------
# Location filter applied to scraped postings:
#   all              -> keep everything, only tag location (default)
#   remote           -> keep only remote roles
#   india            -> keep only India-based (or India-remote) roles
#   india_or_remote  -> keep India or remote roles, drop clearly-foreign onsite
# See scraper/fetch.filter_postings. Default "all" so nothing is dropped.
LOCATION_MODE = os.environ.get("LOCATION_MODE", "all").strip().lower()

# Legacy .env values seed Settings until a local value is saved.
MAX_SENDS_PER_RUN = int(os.environ.get("MAX_SENDS_PER_RUN", "500"))
MAX_CONTACTS_PER_COMPANY = int(os.environ.get("MAX_CONTACTS_PER_COMPANY", "3"))


def limit_defaults():
    """Numeric settings for new installs and stores created before these fields existed."""
    return {
        "daily_send_cap": 500,
        "max_sends_per_run": max(0, MAX_SENDS_PER_RUN),
        "send_gap_min": 20,
        "send_gap_max": 45,
        "company_limit": 25,
        "contact_retry_limit": 5,
        "max_contact_retries": 2,
        "contact_retry_hours": 24,
        "ats_limit": 1000,
        "pythonjobs_limit": 20,
        "golangprojects_limit": 15,
        "fossjobs_limit": 10,
        "max_contacts_per_company": max(0, MAX_CONTACTS_PER_COMPANY),
        "max_apollo_per_run": 25,
        "max_drafts_per_run": 75,
        "max_draft_retries": 1,
        "max_years_experience": 3,
        "themuse_limit": 2,
        "arbeitnow_limit": 2,
        "himalayas_limit": 100,
        "jobicy_limit": 100,
        "hackernews_limit": 20,
        "remotejobs_limit": 100,
        "remotefirst_limit": 100,
        "simplify_internships_limit": 250,
        "simplify_grads_limit": 250,
        "max_address_retries": 2,
        "max_body_words": 150,
        "max_subject_chars": 78,
        "max_cv_mb": 8,
        "drafts_limit": 500,
        "companies_limit": 300,
        "recent_runs_limit": 5,
        "newsletter_limit": 50,
        "csv_roles_limit": 6,
    }
