"""The profile data comes from profile.json under config.PROFILE_DIR. The
suite points that at a fictional fixture; the owner-only test checks the real
profile/ folder when this checkout has one."""

from pathlib import Path

import pytest

from app import profiles
from app.config import ROOT


def test_fixture_profile_loads():
    assert profiles.candidate_name() == "Asha Verma"
    assert profiles.employers() == ["Northwind Labs", "Brightfield Analytics"]


def test_every_track_has_profile():
    assert set(profiles.load_profile()["tracks"]) == set(profiles.TRACKS)


def test_owner_resume_files_exist():
    if not (Path(ROOT) / "profile" / "profile.json").exists():
        pytest.skip("no owner profile in this checkout")
    import json
    files = json.loads((Path(ROOT) / "profile" / "profile.json").read_text())["resume_files"]
    for track, rel in files.items():
        assert (Path(ROOT) / rel).is_file(), f"{track}: missing {rel}"


def test_private_strings_include_resume_projects_and_schools(tmp_path, monkeypatch):
    import json
    from app import config
    (tmp_path / "resume.json").write_text(json.dumps({
        "projects": [{"name": "Zebra Tracker - field kit"}],
        "education": [{"school": "Indian Institute of Technology Delhi"},
                      {"school": "Example College (EC)"}]}))
    monkeypatch.setattr(config, "PROFILE_DIR", tmp_path)
    found = profiles.private_strings()
    assert "Zebra Tracker - field kit" in found and "Zebra Tracker" in found
    assert "IIT Delhi" in found and "Example College" in found
