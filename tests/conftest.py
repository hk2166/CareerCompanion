import pytest

from app import config, store_local


@pytest.fixture(autouse=True)
def isolated_storage(monkeypatch, tmp_path):
    """Default every test to the local backend in a temp dir, so no test can
    reach a real Supabase project even when .env holds real keys."""
    monkeypatch.setattr(config, "SUPABASE_URL", "")
    monkeypatch.setattr(config, "SUPABASE_SERVICE_KEY", "")
    monkeypatch.setattr(store_local, "DB_DIR", tmp_path / "db")
