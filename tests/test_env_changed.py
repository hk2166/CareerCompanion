"""Settings are read from .env once, at startup. An edit made while the app
runs (e.g. setup.sh adding Gmail) must say "restart", not show stale status."""

import os

from fastapi.testclient import TestClient

from app import config


def _env(tmp_path, monkeypatch, changed):
    env = tmp_path / ".env"
    env.write_text("SENDER_EMAIL=\n")
    monkeypatch.setattr(config, "ENV_FILE", env)
    started = env.stat().st_mtime
    monkeypatch.setattr(config, "_ENV_MTIME_AT_START", started)
    if changed:
        os.utime(env, (started + 60, started + 60))
    return env


def test_unchanged_env(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch, changed=False)
    assert config.env_changed_since_start() is False


def test_edited_env_is_noticed(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch, changed=True)
    assert config.env_changed_since_start() is True


def test_missing_env_is_not_a_change(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / "nope.env")
    monkeypatch.setattr(config, "_ENV_MTIME_AT_START", None)
    assert config.env_changed_since_start() is False


def test_pages_say_restart_after_an_edit(tmp_path, monkeypatch):
    from app import main
    _env(tmp_path, monkeypatch, changed=True)
    html = TestClient(main.app).get("/", headers={"accept": "text/html"}).text
    assert ".env changed after the app started" in html
    assert "./start.sh" in html


def test_no_restart_notice_when_unchanged(tmp_path, monkeypatch):
    from app import main
    _env(tmp_path, monkeypatch, changed=False)
    html = TestClient(main.app).get("/", headers={"accept": "text/html"}).text
    assert ".env changed after the app started" not in html
