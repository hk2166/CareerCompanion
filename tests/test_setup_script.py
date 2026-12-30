"""setup.sh / start.sh, and the Python helpers setup.sh calls.

The scripts must run on macOS's built-in bash 3.2 (/bin/bash) as well as a
newer Linux bash, so the shell tests run under both when both exist."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import config, gmail_client

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_gmail  # noqa: E402
import envfile  # noqa: E402
import gmail_auth  # noqa: E402


def _bashes():
    found = []
    for b in (shutil.which("bash"), "/bin/bash"):
        if b and Path(b).exists() and os.path.realpath(b) not in [os.path.realpath(f) for f in found]:
            found.append(b)
    return found


BASHES = [] if os.name == "nt" else _bashes()


SECRET_KEYS = ("SUPABASE_URL", "SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_KEY",
               "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "ENRICH_API_KEY",
               "PROSPEO_API_KEY", "HUNTER_API_KEY", "BOUNCER_API_KEY", "APOLLO_API_KEY", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
               "GOOGLE_REFRESH_TOKEN", "SENDER_EMAIL", "GMAIL_APP_PASSWORD")


def _clean_env(tmp_path, **extra):
    """A shell with none of the app's keys exported and an empty .env."""
    env = {k: v for k, v in os.environ.items() if k not in SECRET_KEYS}
    env["CAREER_ENV_FILE"] = str(tmp_path / ".env")
    env.update(extra)
    return env


def _sourced(bash, snippet, *args, **kw):
    """Runs `snippet` after sourcing setup.sh, which must not start main."""
    return subprocess.run([bash, "-c", "source ./setup.sh; " + snippet, "_", *args],
                          cwd=ROOT, capture_output=True, text=True, timeout=60, **kw)


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("script", ["setup.sh", "start.sh"])
def test_syntax(bash, script):
    result = subprocess.run([bash, "-n", script], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("script", ["setup.sh", "start.sh"])
@pytest.mark.skipif(os.name == "nt", reason="Unix executable bit")
def test_scripts_are_executable(script):
    assert os.access(ROOT / script, os.X_OK)


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("raw,expected", [
    (r"/Users/x/My\ Folder/", "/Users/x/My Folder"),          # dragged into Terminal
    ("'/tmp/a b'", "/tmp/a b"),
    ('"/tmp/a b" ', "/tmp/a b"),
    ("~/x", f"{Path.home()}/x"),
    ("~", str(Path.home())),
    (r"  /tmp/Old\ Copy\ (2)/ ", "/tmp/Old Copy (2)"),       # trailing slash + space
    ("/", "/"),
    ("", ""),
])
def test_normalize_path(bash, raw, expected):
    result = _sourced(bash, 'normalize_path "$1"', raw)
    assert result.returncode == 0, result.stderr
    assert result.stdout.rstrip("\n") == expected


@pytest.mark.parametrize("bash", BASHES)
def test_sourcing_does_not_run_setup(bash):
    result = _sourced(bash, "echo sourced", stdin=subprocess.DEVNULL)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "sourced\n"


@pytest.mark.parametrize("bash", BASHES)
def test_end_of_input_stops_instead_of_looping(bash, tmp_path):
    # A path that doesn't exist makes step 0 ask again; then input runs out.
    # It must stop with a non-zero exit, not loop or carry on.
    env = _clean_env(tmp_path)
    result = _sourced(bash, 'VENV_PY=/missing/python; step_import; echo carried-on',
                      input="/no/such/folder\n", env=env)
    assert result.returncode != 0
    assert "carried-on" not in result.stdout
    assert "Can't find a folder" in result.stdout
    assert "still to do" in result.stdout.lower()
    assert "an AI key" in result.stdout and "Python 3.11/3.12" in result.stdout


@pytest.mark.parametrize("bash", BASHES)
def test_shell_exported_key_counts_as_set(bash, tmp_path):
    env = _clean_env(tmp_path, DEEPSEEK_API_KEY="from-the-shell")
    result = _sourced(bash, "have DEEPSEEK_API_KEY && echo yes", env=env)
    assert result.stdout.splitlines()[-1] == "yes"
    assert "shell environment" in result.stdout
    assert "from-the-shell" not in result.stdout + result.stderr


@pytest.mark.parametrize("bash", BASHES)
def test_storage_needs_no_input_or_remote_access(bash, tmp_path):
    result = _sourced(bash, "step_storage", env=_clean_env(
        tmp_path, SUPABASE_URL="old", SUPABASE_SECRET_KEY="private"),
        stdin=subprocess.DEVNULL)
    assert result.returncode == 0
    assert "data/db" in result.stdout and "private" not in result.stdout


@pytest.mark.parametrize("bash", BASHES)
def test_optional_apollo_key_saved_once_without_echo(bash, tmp_path):
    env = _clean_env(tmp_path)
    first = _sourced(bash, "step_contacts", env=env, input="test-enrich\ntest-apollo\n\n")
    assert first.returncode == 0
    assert envfile.get_value(tmp_path / ".env", "APOLLO_API_KEY") == "test-apollo"
    again = _sourced(bash, "step_contacts", env=env, stdin=subprocess.DEVNULL)
    assert again.returncode == 0 and "Apollo (optional): set." in again.stdout
    assert "test-apollo" not in first.stdout + first.stderr + again.stdout + again.stderr


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="shellcheck not installed")
def test_shellcheck_clean():
    result = subprocess.run(["shellcheck", "setup.sh", "start.sh"], cwd=ROOT,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout


# --- Python helpers setup.sh calls -----------------------------------------

def test_check_gmail_ok(monkeypatch, capsys):
    monkeypatch.setattr(gmail_client, "check_connection",
                        lambda: (True, "me@example.com (app password)"))
    assert check_gmail.main() == 0
    assert capsys.readouterr().out == "ok: me@example.com (app password)\n"


def test_check_gmail_error(monkeypatch, capsys):
    monkeypatch.setattr(gmail_client, "check_connection", lambda: (False, "not set up"))
    assert check_gmail.main() == 1
    assert capsys.readouterr().out == "error: not set up\n"


def test_gmail_auth_write_env_saves_without_printing(monkeypatch, tmp_path, capsys):
    client = tmp_path / "client_secret_test.json"
    client.write_text(json.dumps({"installed": {
        "client_id": "fake-id.apps.googleusercontent.com",
        "client_secret": "fake-client-secret"}}))

    class FakeFlow:
        @classmethod
        def from_client_secrets_file(cls, path, scopes):
            return cls()

        def run_local_server(self, **kw):
            return SimpleNamespace(refresh_token="fake-refresh-token")

    env_file = tmp_path / ".env"
    monkeypatch.setattr(gmail_auth, "InstalledAppFlow", FakeFlow)
    monkeypatch.setattr(envfile, "ENV_FILE", env_file)

    gmail_auth.main([str(client), "--write-env"])

    out = capsys.readouterr().out
    assert "Saved GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN to .env" in out
    for secret in ("fake-id", "fake-client-secret", "fake-refresh-token"):
        assert secret not in out
    values = config.parse_env_text(env_file.read_text())
    assert values["GOOGLE_CLIENT_ID"] == "fake-id.apps.googleusercontent.com"
    assert values["GOOGLE_CLIENT_SECRET"] == "fake-client-secret"
    assert values["GOOGLE_REFRESH_TOKEN"] == "fake-refresh-token"
