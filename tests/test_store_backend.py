import pytest

from app import config, store


def test_both_set_is_supabase(monkeypatch):
    monkeypatch.setattr(config, "SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setattr(config, "SUPABASE_SERVICE_KEY", "k")
    assert config.storage_backend() == "supabase"
    assert store.backend_label() == "Supabase"


def test_neither_set_is_local():
    assert config.storage_backend() == "local"


def test_only_url_raises(monkeypatch):
    monkeypatch.setattr(config, "SUPABASE_URL", "https://x.supabase.co")
    with pytest.raises(RuntimeError, match="SUPABASE_SERVICE_KEY is empty"):
        config.storage_backend()
    assert store.backend_label() == "misconfigured (see error)"


def test_only_key_raises(monkeypatch):
    monkeypatch.setattr(config, "SUPABASE_SERVICE_KEY", "k")
    with pytest.raises(RuntimeError, match="SUPABASE_URL is empty"):
        config.storage_backend()


def test_local_facade_roundtrip():
    assert store.upsert_company("Acme")["id"] == 1
    assert store.get_company(1)["name"] == "Acme"
    assert store.backend_label() == "local files (data/db)"
