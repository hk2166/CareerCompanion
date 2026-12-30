import os
from pathlib import Path

# Must be set before any `app` import: the fixture profile is a fictional
# person, so the suite never depends on whoever owns this checkout.
os.environ["CAREER_ENV_FILE"] = os.devnull
os.environ["CAREER_PROFILE_DIR"] = str(Path(__file__).parent / "fixtures" / "profile")

import pytest

from app import config, store_local


@pytest.fixture(autouse=True)
def isolated_storage(monkeypatch, tmp_path):
    """Use a fresh local directory and blank credentials for each test."""
    monkeypatch.setattr(store_local, "DB_DIR", tmp_path / "db")
    from app import gmail_client
    gmail_client._check_cache.clear()  # the dashboard's SMTP check is cached

    # No real credentials in any test: keys exported in the shell or kept in
    # .env must never reach a real service. Tests that need a value set it.
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY",
                 "HUNTER_API_KEY", "BOUNCER_API_KEY", "APOLLO_API_KEY", "ENRICH_API_KEY", "PROSPEO_API_KEY", "GOOGLE_CLIENT_ID",
                 "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN", "SENDER_EMAIL"):
        monkeypatch.setattr(config, name, "")
    monkeypatch.setattr(config, "GMAIL_APP_PASSWORD", "", raising=False)
    monkeypatch.setattr(config, "LLM_ORDER", ["anthropic", "openai", "deepseek"])
