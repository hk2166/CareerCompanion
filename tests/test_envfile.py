"""scripts/envfile.py: how setup.sh writes .env. Whatever it writes must come
back unchanged through config's own loader."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import config

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import envfile  # noqa: E402

ENVFILE = str(ROOT / "scripts" / "envfile.py")


@pytest.mark.parametrize("value", ["a=b#c", "p@ss word", "sk-ant-xyz"])
def test_round_trip_tricky_values(tmp_path, value):
    path = tmp_path / ".env"
    envfile.set_value(path, "SOME_KEY", value)
    assert config.parse_env_text(path.read_text())["SOME_KEY"] == value
    assert envfile.get_value(path, "SOME_KEY") == value


def test_set_twice_keeps_one_line(tmp_path):
    path = tmp_path / ".env"
    path.write_text("A=1\n")
    envfile.set_value(path, "B", "first")
    envfile.set_value(path, "B", "second")
    lines = path.read_text().splitlines()
    assert [l for l in lines if l.startswith("B=")] == ["B=second"]
    assert lines[0] == "A=1"


def test_preserves_comments_and_other_keys(tmp_path):
    path = tmp_path / ".env"
    path.write_text("# top comment\nA=1\nAB=2\n\n# LLM_ORDER=x\nB=old  \nC=3")
    envfile.set_value(path, "B", "new")
    envfile.set_value(path, "A", "")
    assert path.read_text() == "# top comment\nA=\nAB=2\n\n# LLM_ORDER=x\nB=new\nC=3"
    # A commented-out line is never treated as the key: a new one is appended.
    envfile.set_value(path, "LLM_ORDER", "openai")
    assert path.read_text().endswith("# LLM_ORDER=x\nB=new\nC=3\nLLM_ORDER=openai\n")


def test_updates_the_value_config_reads(tmp_path):
    # config keeps the first of two duplicate lines, so that's the one to change.
    path = tmp_path / ".env"
    path.write_text("K=one\nK=two\n")
    envfile.set_value(path, "K", "three")
    assert config.parse_env_text(path.read_text())["K"] == "three"


def test_creates_from_example_when_missing(tmp_path):
    (tmp_path / ".env.example").write_text("# how to fill this in\nA=\nB=2\n")
    path = tmp_path / ".env"
    envfile.set_value(path, "A", "1")
    assert path.read_text() == "# how to fill this in\nA=1\nB=2\n"
    if os.name != "nt":
        assert (path.stat().st_mode & 0o777) == 0o600


def test_rejects_newline(tmp_path):
    path = tmp_path / ".env"
    path.write_text("A=1\n")
    for bad in ("a\nb", "a\rb", "secret\n"):
        with pytest.raises(ValueError):
            envfile.set_value(path, "A", bad)
    assert path.read_text() == "A=1\n"


def test_rejects_bad_key(tmp_path):
    with pytest.raises(ValueError):
        envfile.set_value(tmp_path / ".env", "NOT A KEY", "x")


def test_get_value_missing_file_or_key(tmp_path):
    path = tmp_path / ".env"
    assert envfile.get_value(path, "A") == ""
    path.write_text("A=1\n")
    assert envfile.get_value(path, "B") == ""


def _cli(args, env_file, **kw):
    env = {**os.environ, "CAREER_ENV_FILE": str(env_file)}
    return subprocess.run([sys.executable, ENVFILE, *args], env=env,
                          capture_output=True, text=True, timeout=30, **kw)


def test_cli_set_reads_stdin(tmp_path):
    path = tmp_path / ".env"
    path.write_text("X=1\n")
    args = ["set", "API_TOKEN"]
    result = _cli(args, path, input="secret\n")
    assert result.returncode == 0, result.stderr
    assert "secret" not in " ".join([ENVFILE, *args])
    assert "secret" not in result.stdout + result.stderr
    assert config.parse_env_text(path.read_text()) == {"X": "1", "API_TOKEN": "secret"}

    got = _cli(["get", "API_TOKEN"], path)
    assert got.returncode == 0 and got.stdout == "secret\n"
    assert _cli(["get", "NOPE"], path).stdout == "\n"


def test_cli_rejects_multiline_stdin(tmp_path):
    path = tmp_path / ".env"
    result = _cli(["set", "A"], path, input="one\ntwo\n")
    assert result.returncode != 0
    assert not path.exists()


# .env.example is copied to .env on the first save. A placeholder there would
# read as "already set" (setup would skip the question).
SECRET_KEYS = [
    "ANTHROPIC_API_KEY", "HUNTER_API_KEY", "BOUNCER_API_KEY", "APOLLO_API_KEY",
    "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "ENRICH_API_KEY", "PROSPEO_API_KEY",
    "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN",
    "SENDER_EMAIL", "GMAIL_APP_PASSWORD",
]
DEFAULT_KEYS = ["ANTHROPIC_MODEL", "OPENAI_MODEL", "DEEPSEEK_MODEL",
                "LOCATION_MODE", "MAX_SENDS_PER_RUN", "MAX_CONTACTS_PER_COMPANY"]


def test_env_example_ships_empty_secrets():
    values = config.parse_env_text((ROOT / ".env.example").read_text())
    assert not {"SUPABASE_URL", "SUPABASE_SECRET_KEY", "APP_SECRET_KEY"} & values.keys()
    for key in SECRET_KEYS:
        assert key in values, key
        assert values[key] == "", f"{key} must be empty in .env.example"
    for key in DEFAULT_KEYS:
        assert values.get(key), f"{key} keeps its default in .env.example"


def test_existing_loose_env_is_tightened(tmp_path):
    path = tmp_path / ".env"
    path.write_text("A=1\n")
    path.chmod(0o644)
    envfile.set_value(path, "A", "2")
    if os.name != "nt":
        assert (path.stat().st_mode & 0o777) == 0o600
