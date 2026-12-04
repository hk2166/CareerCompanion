import subprocess
from pathlib import Path

import pytest

from app import config, profiles

ROOT = Path(__file__).resolve().parent.parent

BANNED_PREFIXES = (".env", "data/", "client_secret", "profile/", "clientscout/", "resume_assets/")


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout


def _shipped_files():
    listed = _git("ls-files", "--cached", "--others", "--exclude-standard", "-z")
    paths = [p for p in listed.decode().split("\0") if p and (ROOT / p).is_file()]
    attrs = _git("check-attr", "export-ignore", "-z", "--", *paths).decode().split("\0")
    ignored = set()
    for i in range(0, len(attrs) - 2, 3):
        if attrs[i + 2] == "set":
            ignored.add(attrs[i])
    return [p for p in paths if p not in ignored]


@pytest.mark.skipif(
    not ((ROOT / ".git").exists() and (ROOT / "profile" / "profile.json").exists()),
    reason="only meaningful in the owner's checkout",
)
def test_shipped_files_carry_nothing_personal(monkeypatch):
    monkeypatch.setattr(config, "PROFILE_DIR", ROOT / "profile")
    shipped = _shipped_files()
    assert shipped

    # .env.example is the template recipients copy; it is scanned below too.
    bad = [
        p for p in shipped
        if (p.startswith(BANNED_PREFIXES) and p != ".env.example") or p.endswith(".pdf")
    ]
    assert not bad, f"must not ship: {bad}"

    needles = [s.lower().encode() for s in profiles.private_strings()]
    assert needles
    hits = []
    for p in shipped:
        data = (ROOT / p).read_bytes().lower()
        hits += [f"{p}: {n.decode()}" for n in needles if n in data]
    assert not hits, "personal strings in shipped files:\n" + "\n".join(hits)
