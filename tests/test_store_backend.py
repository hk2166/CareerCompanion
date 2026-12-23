"""Legacy configuration cannot activate remote storage or hosted routes."""

import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from app import config, main, store


def test_local_facade_roundtrip():
    assert store.upsert_company("Acme")["id"] == 1
    assert store.get_company_by_name("Acme")["name"] == "Acme"
    assert store.backend_label() == "local files (data/db)"


@pytest.mark.parametrize("legacy", [
    {"SUPABASE_URL": "https://example.invalid"},
    {"SUPABASE_SECRET_KEY": "unused"},
    {"NEXT_PUBLIC_SUPABASE_URL": "https://example.invalid", "SUPABASE_SERVICE_KEY": "unused"},
    {"SUPABASE_URL": "https://example.invalid", "SUPABASE_SECRET_KEY": "unused",
     "APP_SECRET_KEY": "disabled"},
])
def test_legacy_environment_uses_local_store(tmp_path, legacy):
    env = dict(os.environ, CAREER_DATA_DIR=str(tmp_path), **legacy)
    subprocess.run([sys.executable, "-c",
        "from app import config, store; import sys; "
        "assert config.storage_backend() == 'local'; "
        "assert 'supabase' not in sys.modules; store.upsert_company('Example')"],
        cwd=config.ROOT, env=env, check=True)
    assert (tmp_path / "db" / "companies.json").is_file()


@pytest.mark.parametrize("url", ["/login", "/logout", "/admin", "/invite/example",
                                 "/settings/gmail", "/settings/password"])
def test_hosted_routes_are_gone(url):
    client = TestClient(main.app)
    assert client.get(url).status_code == 404
    assert client.post(url).status_code == 404


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_loopback_only(host):
    c = TestClient(main.app, base_url=f"http://{host}:8000", client=("127.0.0.1", 123))
    assert c.get("/health").status_code == 200
    assert c.post("/settings", headers={"origin": f"http://{host}:8000"}).status_code == 200
    assert c.post("/settings", headers={"origin": "https://example.org"}).status_code == 403
    assert c.post("/settings", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert c.get("/", headers={"host": "example.org"}).status_code == 403


def test_remote_peer_refused_even_with_local_hostname():
    client = TestClient(main.app, base_url="http://localhost", client=("192.0.2.1", 1000))
    assert client.get("/health").status_code == 403


def test_legacy_hidden_rows_remain_private():
    draft = store.insert_draft({"user_id": 2, "subject": "legacy"})
    assert store.get_draft(draft["id"]) is None
    assert store.approve_drafts([draft["id"]]) == 0
    assert store.all_drafts() == []
