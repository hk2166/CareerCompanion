"""Candidate memory: loading, and the GitHub-sync marker surgery -- the sync
must only ever rewrite the block between the markers."""

import pytest

from app import memory
from app.config import ROOT


FAKE_REPOS = [
    {"name": "PixelPipe", "fork": False, "language": "Python",
     "stargazers_count": 3, "topics": ["fastapi", "video"],
     "description": "Streams video frames to a display", "html_url": "https://github.com/ashaverma-dev/PixelPipe"},
    {"name": "some-fork", "fork": True, "language": "C",
     "stargazers_count": 0, "topics": [], "description": "",
     "html_url": "https://github.com/ashaverma-dev/some-fork"},
    {"name": "FeedMerge", "fork": False, "language": "TypeScript",
     "stargazers_count": 0, "topics": [], "description": None,
     "html_url": "https://github.com/ashaverma-dev/FeedMerge"},
]


def test_sync_replaces_only_marker_block(tmp_path, monkeypatch):
    f = tmp_path / "candidate_memory.md"
    f.write_text(
        "# Memory\n\nHand-written intro stays.\n\n"
        f"{memory._GH_START}\nold generated stuff\n{memory._GH_END}\n\n"
        "Hand-written outro stays too.\n")
    monkeypatch.setattr(memory, "MEMORY_FILE", f)
    monkeypatch.setattr(memory, "_fetch_repos", lambda u, timeout=15: FAKE_REPOS)

    ok, detail = memory.sync_github("ashaverma-dev")
    assert ok, detail
    text = f.read_text()
    assert "Hand-written intro stays." in text
    assert "Hand-written outro stays too." in text
    assert "old generated stuff" not in text
    assert "PixelPipe" in text and "FeedMerge" in text
    assert "some-fork" not in text  # forks excluded


def test_sync_appends_section_when_markers_missing(tmp_path, monkeypatch):
    f = tmp_path / "candidate_memory.md"
    f.write_text("# Memory\n\nJust notes.\n")
    monkeypatch.setattr(memory, "MEMORY_FILE", f)
    monkeypatch.setattr(memory, "_fetch_repos", lambda u, timeout=15: FAKE_REPOS)

    ok, _ = memory.sync_github("ashaverma-dev")
    assert ok
    text = f.read_text()
    assert memory._GH_START in text and memory._GH_END in text
    assert "Just notes." in text


def test_sync_failure_is_graceful(tmp_path, monkeypatch):
    f = tmp_path / "candidate_memory.md"
    f.write_text("# Memory\n")
    monkeypatch.setattr(memory, "MEMORY_FILE", f)

    def boom(u, timeout=15):
        raise RuntimeError("network down")
    monkeypatch.setattr(memory, "_fetch_repos", boom)

    ok, detail = memory.sync_github("ashaverma-dev")
    assert not ok and "network down" in detail
    assert f.read_text() == "# Memory\n"  # untouched on failure


def test_load_memory_caps_length(tmp_path, monkeypatch):
    f = tmp_path / "candidate_memory.md"
    f.write_text("x" * 20000)
    monkeypatch.setattr(memory, "MEMORY_FILE", f)
    assert len(memory.load_memory()) == memory.MAX_PROMPT_CHARS


def test_load_memory_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "MEMORY_FILE", tmp_path / "nope.md")
    assert memory.load_memory() == ""


def test_profile_memory_file_loads():
    text = memory.load_memory()
    assert "Asha" in text


def test_owner_memory_file_loads():
    path = ROOT / "profile" / "candidate_memory.md"
    if not path.exists():
        pytest.skip("no owner profile in this checkout")
    assert memory.load_memory(max_chars=100000).strip()
