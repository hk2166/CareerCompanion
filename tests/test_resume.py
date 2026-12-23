"""Resume editor: the seed covers every track, normalize() keeps payloads
consistent, each track renders to a PDF, and the HTTP round-trip works."""

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
import io

from app import main, resume, store


@pytest.fixture
def seed():
    return resume.normalize(resume.load_seed())


def test_seed_is_stable_under_normalize(seed):
    assert resume.normalize(seed) == seed
    for t in resume.TRACKS:
        assert seed["summaries"][t]
        assert seed["tracks"][t]["projects"], t


def test_normalize_drops_dangling_ids_and_dedupes(seed):
    seed["projects"].append(dict(seed["projects"][0]))  # duplicate id
    seed["tracks"]["dev"]["projects"].append("does-not-exist")
    out = resume.normalize(seed)
    ids = [p["id"] for p in out["projects"]]
    assert len(ids) == len(set(ids))
    assert "does-not-exist" not in out["tracks"]["dev"]["projects"]


def test_normalize_rejects_non_object():
    with pytest.raises(ValueError):
        resume.normalize(["nope"])


def test_resolve_follows_track_order(seed):
    order = list(reversed(seed["tracks"]["dev"]["projects"]))
    seed["tracks"]["dev"]["projects"] = order
    assert [p["id"] for p in resume.resolve(seed, "dev")["projects"]] == order


@pytest.mark.parametrize("track", resume.TRACKS)
def test_every_track_renders(seed, track):
    pdf = resume.render_track_pdf(track, seed)
    pages = PdfReader(io.BytesIO(pdf)).pages
    assert "Asha Verma" in pages[0].extract_text()
    # The original LaTeX resumes are 2 pages. Nested KeepTogethers once
    # pushed every section onto its own page and made it 4.
    assert len(pages) <= 2


def test_bold_markup_and_escaping(seed):
    seed["projects"][0]["bullets"] = ["**Tech:** a < b & c"]
    seed["tracks"]["dev"]["projects"] = [seed["projects"][0]["id"]]
    pdf = resume.render_track_pdf("dev", seed)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Tech: a < b & c" in text and "**" not in text


def test_plain_text_mentions_new_project(seed):
    seed["projects"].append({"id": "proj-new", "name": "RoverNet", "date": "2026",
                             "links": [], "bullets": ["Built a rover"]})
    seed["tracks"]["robotics"]["projects"].append("proj-new")
    assert "RoverNet" in resume.plain_text(resume.resolve(seed, "robotics"))
    assert "RoverNet" not in resume.plain_text(resume.resolve(seed, "dev"))


@pytest.fixture
def local_files(monkeypatch, tmp_path):
    """Point saves at a temp dir so tests never touch profile/."""
    monkeypatch.setattr(resume, "SAVED_FILE", tmp_path / "saved.json")
    monkeypatch.setattr(resume, "PREVIOUS_FILE", tmp_path / "saved.prev.json")
    return tmp_path


def test_http_roundtrip(local_files, seed):
    client = TestClient(main.app)

    assert "Resume" in client.get("/resume").text
    assert client.post("/resume/undo-save").status_code == 404
    r = client.post("/resume/preview?track=ai_ml", json=seed)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")

    seed["name"] = "Asha K Verma"
    assert client.post("/resume/save", json=seed).json()["ok"]
    assert resume.load() == (resume.normalize(seed), "saved")
    r = client.get("/resume/dev.pdf")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]

    seed["name"] = "Changed Again"
    client.post("/resume/save", json=seed)
    assert client.post("/resume/undo-save").json()["data"]["name"] == "Asha K Verma"

    assert client.post("/resume/preview", json=[1]).status_code == 400
    assert client.get("/resume/nope.pdf").status_code == 404


def test_resume_never_touches_database(local_files, monkeypatch, seed):
    def no_db():
        raise AssertionError("resume code must not use Supabase")
    monkeypatch.setattr(store, "save_settings", no_db)
    resume.save(seed)
    assert resume.load()[1] == "saved"
    assert resume.load_previous() is None


def test_write_failure_reaches_the_editor(monkeypatch, tmp_path, seed):
    """The editor shows the JSON `error`; a bare 500 would hide the reason."""
    blocked = tmp_path / "file"
    blocked.write_text("existing data")
    monkeypatch.setattr(resume, "SAVED_FILE", blocked / "saved.json")
    r = TestClient(main.app).post("/resume/save", json=seed)
    assert r.status_code == 500
    assert "couldn't write" in r.json()["error"]
