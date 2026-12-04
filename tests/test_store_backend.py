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


def test_missing_tables_page_says_how_to_create_them(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main

    monkeypatch.setattr(config, "SUPABASE_URL", "https://abcref.supabase.co")

    def no_tables(*a, **k):
        raise APIError({"message": "Could not find the table 'public.settings' "
                        "in the schema cache", "code": "PGRST205",
                        "hint": None, "details": None})
    monkeypatch.setattr(store, "get_settings", no_tables)
    r = TestClient(main.app).get("/settings", headers={"accept": "text/html"})
    assert r.status_code == 503
    assert "supabase_schema.sql" in r.text
    assert "https://supabase.com/dashboard/project/abcref/sql/new" in r.text


def test_local_facade_roundtrip():
    assert store.upsert_company("Acme")["id"] == 1
    assert store.get_company(1)["name"] == "Acme"
    assert store.backend_label() == "local files (data/db)"
