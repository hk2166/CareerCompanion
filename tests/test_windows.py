from unittest.mock import Mock

import uvicorn

from app.config import parse_env_text
from scripts import windows


def test_windows_setup_with_spaces(monkeypatch, tmp_path, capsys):
    path = tmp_path / "My project" / ".env"
    path.parent.mkdir()
    monkeypatch.setattr(windows.config, "ENV_FILE", path)
    monkeypatch.setattr("builtins.input", Mock(side_effect=["2", "example-model"]))
    monkeypatch.setattr(windows.getpass, "getpass", lambda _: "test-key")
    windows.setup()
    assert "test-key" not in capsys.readouterr().out
    assert parse_env_text(path.read_text(encoding="utf-8")) == {
        "OPENAI_API_KEY": "test-key", "OPENAI_MODEL": "example-model"}


def test_windows_launcher_reuses_existing_dashboard(monkeypatch):
    monkeypatch.setenv("PORT", "8123")
    monkeypatch.setattr(windows, "ready", lambda url: True)
    launch, browser = Mock(), Mock()
    monkeypatch.setattr(uvicorn, "run", launch)
    monkeypatch.setattr(windows.webbrowser, "open", browser)
    windows.start()
    browser.assert_called_once_with("http://127.0.0.1:8123")
    launch.assert_not_called()


def test_windows_launcher_binds_loopback(monkeypatch):
    monkeypatch.setenv("PORT", "8123")
    monkeypatch.setattr(windows, "ready", lambda url: False)
    monkeypatch.setattr(windows.threading, "Thread", Mock())
    launch = Mock()
    monkeypatch.setattr(uvicorn, "run", launch)
    windows.start()
    launch.assert_called_once_with("app.main:app", host="127.0.0.1", port=8123,
                                   proxy_headers=False, access_log=False)
