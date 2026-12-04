import os
import subprocess
import sys

import pytest
from postgrest.exceptions import APIError

from app import config, store


def test_both_set_is_supabase(monkeypatch):
    monkeypatch.setattr(config, "SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setattr(config, "SUPABASE_SECRET_KEY", "k")
    assert config.storage_backend() == "supabase"
    assert store.backend_label() == "Supabase"


def test_neither_set_is_local():
    assert config.storage_backend() == "local"


def test_only_url_raises(monkeypatch):
    monkeypatch.setattr(config, "SUPABASE_URL", "https://x.supabase.co")
    with pytest.raises(RuntimeError, match="SUPABASE_SECRET_KEY is empty"):
        config.storage_backend()
    assert store.backend_label() == "misconfigured (see error)"


def test_only_key_raises(monkeypatch):
    monkeypatch.setattr(config, "SUPABASE_SECRET_KEY", "k")
    with pytest.raises(RuntimeError, match="SUPABASE_URL is empty"):
        config.storage_backend()


def _config_in_subprocess(tmp_path, **env_vars):
    """Imports app.config fresh with only these Supabase values in the
    environment (and an empty .env), and returns its Supabase settings."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("SUPABASE_", "NEXT_PUBLIC_SUPABASE_"))}
    env.update(env_vars, CAREER_ENV_FILE=str(tmp_path / ".env"))
    out = subprocess.run(
        [sys.executable, "-c",
         "from app import config; print(config.SUPABASE_URL); "
         "print(bool(config.SUPABASE_SECRET_KEY))"],
        cwd=config.ROOT, env=env, capture_output=True, text=True, check=True)
    return out.stdout.split()


def test_reads_supabase_copy_all_block(tmp_path):
    # Supabase's "Copy all" .env block: only URL + secret key are used.
    (tmp_path / ".env").write_text(
        "SUPABASE_URL=https://abc.supabase.co\n"
        "SUPABASE_PUBLISHABLE_KEY=sb_publishable_x\n"
        "SUPABASE_SECRET_KEY=sb_secret_y\n"
        "SUPABASE_JWKS_URL=https://abc.supabase.co/auth/v1/.well-known/jwks.json\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("SUPABASE_", "NEXT_PUBLIC_SUPABASE_"))}
    env["CAREER_ENV_FILE"] = str(tmp_path / ".env")
    out = subprocess.run(
        [sys.executable, "-c",
         "from app import config; print(config.SUPABASE_URL); "
         "print(config.SUPABASE_SECRET_KEY == 'sb_secret_y'); "
         "print(config.storage_backend())"],
        cwd=config.ROOT, env=env, capture_output=True, text=True, check=True)
    assert out.stdout.split() == ["https://abc.supabase.co", "True", "supabase"]


def test_old_service_key_name_still_read(tmp_path):
    # Deployments that still set SUPABASE_SERVICE_KEY keep working.
    assert _config_in_subprocess(
        tmp_path, SUPABASE_URL="https://abc.supabase.co",
        SUPABASE_SERVICE_KEY="legacy") == ["https://abc.supabase.co", "True"]


@pytest.mark.parametrize("code, message, heading", [
    # A new project before supabase_schema.sql has run.
    ("PGRST205", "Could not find the table 'public.drafts' in the schema cache",
     "Create the tables"),
    # Newer projects don't grant the API roles access to tables made in SQL.
    ("42501", "permission denied for table drafts",
     "Give the app access to its tables"),
])
def test_database_setup_page_says_what_to_run(monkeypatch, code, message, heading):
    from fastapi.testclient import TestClient
    from app import main

    monkeypatch.setattr(config, "SUPABASE_URL", "https://abcref.supabase.co")

    def fails(*a, **k):
        raise APIError({"message": message, "code": code, "hint": None,
                        "details": None})
    monkeypatch.setattr(store, "get_settings", fails)
    r = TestClient(main.app).get("/settings", headers={"accept": "text/html"})
    assert r.status_code == 503
    assert heading in r.text
    assert "supabase_schema.sql" in r.text
    assert "https://supabase.com/dashboard/project/abcref/sql/new" in r.text


def test_schema_grants_the_secret_key_role_access():
    sql = (config.ROOT / "supabase_schema.sql").read_text().lower()
    assert "grant usage on schema public to service_role;" in sql
    assert ("grant select, insert, update, delete on all tables in schema public "
            "to service_role;") in sql
    assert "grant usage, select on all sequences in schema public to service_role;" in sql


def test_local_facade_roundtrip():
    assert store.upsert_company("Acme")["id"] == 1
    assert store.get_company(1)["name"] == "Acme"
    assert store.backend_label() == "local files (data/db)"
