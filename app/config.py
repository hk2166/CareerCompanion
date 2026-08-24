"""Environment configuration. Everything secret comes from env vars --
never hardcode a key here, this is a git repo."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env_file():
    """Minimal .env loader so `python -m app.main` works locally without
    extra tooling. On Render the env vars are set in the dashboard and this
    is a no-op."""
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file()


def _require(name):
    val = os.environ.get(name, "").strip()
    if not val:
        raise RuntimeError(
            f"{name} is not set. Copy .env.example to .env and fill it in "
            f"(local), or add it under Environment on Render (deployed). "
            f"See SETUP.md."
        )
    return val


# --- Supabase -------------------------------------------------------------
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
# Service-role key: server-side only, bypasses row-level security. Never ship
# this to a browser -- this app never sends it past the backend.
SUPABASE_SERVICE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "").strip()

# --- DeepSeek (drafting) ---------------------------------------------------
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip()
DEEPSEEK_BASE_URL = "https://api.deepseek.com"

# --- Enrichment providers -------------------------------------------------
ENRICH_API_KEY = os.environ.get("ENRICH_API_KEY", "").strip()
PROSPEO_API_KEY = os.environ.get("PROSPEO_API_KEY", "").strip()

# --- Gmail (GCP OAuth) ----------------------------------------------------
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REFRESH_TOKEN = os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip()
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "").strip()

# --- Dashboard auth -------------------------------------------------------
# Single shared password -- this dashboard can send email as you, so it must
# not be world-open once deployed on a public Render URL.
DASHBOARD_PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "").strip()
SESSION_SECRET = os.environ.get("SESSION_SECRET", "").strip() or "dev-only-insecure-secret"

# --- Safety rails ---------------------------------------------------------
# Hard ceiling on sends per run, independent of the dashboard setting.
MAX_SENDS_PER_RUN = int(os.environ.get("MAX_SENDS_PER_RUN", "25"))
# Contacts to enrich per company (CEO/CTO/HR -> 3 is the natural cap).
MAX_CONTACTS_PER_COMPANY = int(os.environ.get("MAX_CONTACTS_PER_COMPANY", "3"))


def require_supabase():
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_SERVICE_KEY must be set. See SETUP.md step 3."
        )
    return SUPABASE_URL, SUPABASE_SERVICE_KEY
