"""Environment configuration. Everything secret comes from env vars --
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
    On Render the env vars are set in the dashboard and this is a no-op."""
    if not ENV_FILE.exists():
        return
    for key, value in parse_env_text(ENV_FILE.read_text()).items():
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

# Where the local JSON backend (app/store_local.py) keeps its files.
# The candidate's own files (profile.json, resume, memory, CV PDFs).
PROFILE_DIR = Path(os.environ.get("CAREER_PROFILE_DIR") or ROOT / "profile")

DATA_DIR = Path(os.environ.get("CAREER_DATA_DIR") or ROOT / "data")


def _require(name):
    val = os.environ.get(name, "").strip()
    if not val:
        raise RuntimeError(
            f"{name} is not set. Run ./setup.sh, or set it in .env by hand "
            f"(see SETUP.md)."
        )
    return val


# --- Supabase -------------------------------------------------------------
# Accept the Next.js-style name too: the same project URL often already lives
# under NEXT_PUBLIC_SUPABASE_URL in an existing .env.
SUPABASE_URL = (os.environ.get("SUPABASE_URL")
                or os.environ.get("NEXT_PUBLIC_SUPABASE_URL", "")).strip()
# Secret key (sb_secret_..., from Supabase's "Copy all" .env block): server-side
# only, bypasses row-level security, never sent past the backend. The block's
# SUPABASE_PUBLISHABLE_KEY and SUPABASE_JWKS_URL aren't used. SUPABASE_SERVICE_KEY
# is the old name, still read so existing deployments keep working.
SUPABASE_SECRET_KEY = (os.environ.get("SUPABASE_SECRET_KEY")
                       or os.environ.get("SUPABASE_SERVICE_KEY", "")).strip()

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

# --- Safety rails ---------------------------------------------------------
# Hard ceiling on sends per run, independent of the dashboard setting.
MAX_SENDS_PER_RUN = int(os.environ.get("MAX_SENDS_PER_RUN", "25"))
# Contacts to enrich per company (CEO/CTO/HR -> 3 is the natural cap).
MAX_CONTACTS_PER_COMPANY = int(os.environ.get("MAX_CONTACTS_PER_COMPANY", "3"))


# --- Accounts (hosted copy) -------------------------------------------------
# Setting APP_SECRET_KEY turns on logins, the admin page and invite links.
# It signs the login cookie and encrypts the Gmail app passwords people give
# the app, so changing it logs everyone out and makes the stored Gmail app
# passwords unreadable (each person then enters theirs again). Make one with:
#   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
# Without it the app is a single-user local copy with no login.
APP_SECRET_KEY = os.environ.get("APP_SECRET_KEY", "").strip()
# The first admin account (user 1), created at startup when there are no
# users yet. Change the password from Settings after the first login.
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "").strip().lower()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
INVITE_DAYS = int(os.environ.get("INVITE_DAYS") or "7")
# Pipeline runs spend the AI and contact-lookup credits, so people other
# than the admin get a daily number of runs and a smaller company limit.
MAX_RUNS_PER_USER_PER_DAY = int(os.environ.get("MAX_RUNS_PER_USER_PER_DAY") or "3")
USER_MAX_COMPANIES_PER_RUN = int(os.environ.get("USER_MAX_COMPANIES_PER_RUN") or "25")


def storage_backend():
    """'supabase' when both Supabase variables are set, 'local' when neither
    is. Exactly one set is a mistake worth a clear error, not a silent
    fallback to local files."""
    if SUPABASE_URL and SUPABASE_SECRET_KEY:
        return "supabase"
    if SUPABASE_URL:
        missing, present = "SUPABASE_SECRET_KEY", "SUPABASE_URL"
    elif SUPABASE_SECRET_KEY:
        missing, present = "SUPABASE_URL", "SUPABASE_SECRET_KEY"
    else:
        return "local"
    raise RuntimeError(
        f"{present} is set but {missing} is empty. Set both to use "
        f"Supabase, or remove both to keep data in local files.")


def require_supabase():
    if not SUPABASE_URL or not SUPABASE_SECRET_KEY:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_SECRET_KEY must be set. See SETUP.md step 4."
        )
    return SUPABASE_URL, SUPABASE_SECRET_KEY
