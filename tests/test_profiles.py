"""The resume files referenced by app/profiles.py must exist on disk --
they're attached to outgoing emails, and a renamed/moved PDF would silently
turn every send into a no-attachment email."""

from pathlib import Path

from app import profiles
from app.config import ROOT


def test_every_track_resume_exists():
    for track, rel in profiles.RESUME_FILES.items():
        assert (Path(ROOT) / rel).is_file(), f"{track}: missing {rel}"


def test_every_track_has_profile_and_resume():
    assert set(profiles.PROFILES) == set(profiles.RESUME_FILES)


def test_employer_lists_consistent():
    assert profiles.CURRENT_EMPLOYER in profiles.ALL_EMPLOYERS
    assert len(profiles.ALL_EMPLOYERS) == len(set(profiles.ALL_EMPLOYERS))
