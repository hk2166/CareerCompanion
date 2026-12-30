#!/usr/bin/env python3
"""Reads and writes single values in .env, for setup.sh.

    python scripts/envfile.py get KEY     # prints the value (empty if unset)
    python scripts/envfile.py set KEY     # reads the value from stdin

`set` takes the value on stdin so a secret never shows up in a process
listing or shell history. It replaces the KEY= line in place, or appends one,
and leaves every other line and comment as it was. A missing .env is first
copied from .env.example. Values are read back with app/config.py's own
parser, so what setup writes is exactly what the app loads.
"""

import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import ENV_FILE, parse_env_text  # noqa: E402

_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def _check_key(key):
    if not _KEY.match(key or ""):
        raise ValueError(f"not a valid .env key: {key!r}")


def _key_of(line):
    """The key a KEY=value line sets, or None for comments and blanks."""
    s = line.strip()
    if not s or s.startswith("#") or "=" not in s:
        return None
    return s.partition("=")[0].strip()


def get_value(path, key):
    path = Path(path)
    if not path.exists():
        return ""
    return parse_env_text(path.read_text(encoding="utf-8")).get(key, "")


def set_value(path, key, value):
    _check_key(key)
    if "\n" in value or "\r" in value:
        raise ValueError(f"{key}: a value can't contain a line break")
    value = value.strip()

    path = Path(path)
    if path.exists():
        text = path.read_text(encoding="utf-8")
    else:
        example = path.with_name(".env.example")
        text = example.read_text(encoding="utf-8") if example.exists() else ""

    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if _key_of(line) == key:
            ending = line[len(line.rstrip("\r\n")):]
            lines[i] = f"{key}={value}{ending}"
            break
    else:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += "\n"
        lines.append(f"{key}={value}\n")

    # Write a temp file and rename it over .env, so an interrupted save
    # can't leave .env half-written.
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(lines))
        os.chmod(tmp, 0o600)  # it holds secrets, whatever it was before
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] not in ("get", "set"):
        print(__doc__, file=sys.stderr)
        return 2
    command, key = argv
    try:
        if command == "get":
            _check_key(key)
            print(get_value(ENV_FILE, key))
        else:
            value = sys.stdin.read()
            if value.endswith("\n"):
                value = value[:-1]
            set_value(ENV_FILE, key, value)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
