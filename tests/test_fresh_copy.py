"""A recipient's copy has no profile.json: it runs from Settings and an
uploaded CV."""

import pytest

from app import (config, drafter, gmail_client, memory, pipeline, profiles,
                 resume, sender, store)


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    d = tmp_path / "profile"
    d.mkdir()
    monkeypatch.setattr(config, "PROFILE_DIR", d)
    monkeypatch.setattr(resume, "SEED_FILE", d / "resume.json")
    monkeypatch.setattr(resume, "SAVED_FILE", d / "resume_saved.json")
    monkeypatch.setattr(resume, "PREVIOUS_FILE", d / "resume_saved.prev.json")
    monkeypatch.setattr(memory, "MEMORY_FILE", d / "candidate_memory.md")
    return d


def test_attachment_uses_uploaded_docx_with_unicode_name(fresh, monkeypatch):
    monkeypatch.setattr(store, "get_settings", lambda: {"sender_name": "Zoë Ångström"})
    profiles.save_uploaded_cv(b"DOCXBYTES", "Résumé final.DOCX")
    data, name = sender._resume_attachment({"job_id": None})
    assert data == b"DOCXBYTES" and name == "Zoë_Ångström_Resume.docx"


def test_has_profile_needs_name_and_summary(fresh):
    assert not profiles.has_profile({})
    assert not profiles.has_profile({"sender_name": "Zoe"})
    assert profiles.has_profile({"sender_name": "Zoe", "resume_summary": "Built things"})


def test_has_profile_true_with_profile_file(monkeypatch):
    # conftest's fixture profile exists
    assert profiles.has_profile({})


def test_profile_for_category_uses_settings_without_profile_file(fresh):
    p = profiles.profile_for_category("dev", {
        "sender_name": "Zoe", "sender_headline": "Engineer",
        "resume_summary": "Built things", "tone_instructions": "Plain"})
    assert p["name"] == "Zoe" and p["headline"] == "Engineer"
    assert p["resume_summary"] == "Built things"
    assert p["extra_notes"] == "" and p["tone_instructions"] == "Plain"
    assert p["resume_file"] == ""


def test_profile_for_category_empty_without_anything(fresh):
    p = profiles.profile_for_category("dev", {})
    assert p["name"] == "" and p["resume_summary"] == ""


def test_resume_load_falls_back_to_template(fresh):
    data, source = resume.load()
    assert source == "template" and data["name"] == ""
    resume.normalize(data)


def test_send_blocked_without_resume(fresh, monkeypatch):
    draft = {"id": 7, "status": "approved", "job_id": None, "contact_id": 1,
             "company_id": 1, "subject": "Hi", "body": "Hello there"}
    updates = []
    monkeypatch.setattr(store, "get_settings", lambda: {})
    monkeypatch.setattr(store, "get_draft", lambda _id: dict(draft))
    monkeypatch.setattr(store, "claim_draft_for_send", lambda _id: dict(draft))
    monkeypatch.setattr(store, "get_contact", lambda _id: {"email": "a@b.co"})
    monkeypatch.setattr(store, "update_draft", lambda _id, patch: updates.append(patch))
    monkeypatch.setattr(drafter, "outgoing_rules", lambda job=None, data=None: ([], ""))

    def no_send(**kw):
        raise AssertionError("must not reach Gmail")
    monkeypatch.setattr(gmail_client, "send_email", no_send)
    ok, detail = sender.send_draft(7)
    assert not ok and "no resume to attach" in detail
    assert updates[-1] == {"status": "approved"}


def test_pipeline_skips_drafting_without_profile(fresh, monkeypatch):
    logs = []
    monkeypatch.setattr(store, "get_settings", lambda: {})
    monkeypatch.setattr(store, "get_ats_companies", lambda: [])
    monkeypatch.setattr(pipeline, "_draft_for_contacts",
                        lambda *a, **k: pytest.fail("drafter must not run"))
    monkeypatch.setattr(store, "contacts_without_drafts",
                        lambda limit=0: pytest.fail("must not look for contacts"))
    monkeypatch.setattr(pipeline, "fetch_all", lambda ats, log=None: [])
    pipeline.run_pipeline(do_enrich=False, do_draft=True, log=logs.append)
    assert any("set up your profile first" in m for m in logs)


def test_upload_replaces_previous_cv(fresh):
    profiles.save_uploaded_cv(b"a", "cv.pdf")
    profiles.save_uploaded_cv(b"b", "notes.txt")
    assert sorted(p.name for p in fresh.glob("cv.*")) == ["cv.txt"]
    assert profiles.uploaded_cv().name == "cv.txt"


def test_attachment_label(fresh):
    assert "nothing yet" in profiles.attachment_label()
    profiles.save_uploaded_cv(b"a", "x.pdf")
    assert profiles.attachment_label() == "your uploaded CV (cv.pdf)"


def test_upload_route_keeps_cv_in_tmp(fresh, monkeypatch):
    from fastapi.testclient import TestClient
    from app import cv_parser, main

    class P:
        name, headline, resume_summary = "Zoe", "Eng", "Built"
    monkeypatch.setattr(cv_parser, "profile_from_upload", lambda raw, fn: P())
    r = TestClient(main.app).post("/settings/upload-cv",
                                  files={"cv_file": ("My CV.docx", b"xyz")})
    assert r.status_code == 200 and "kept and attached" in r.text
    assert (fresh / "cv.docx").read_bytes() == b"xyz"


def _save_resume(fresh):
    data, _ = resume.load()
    data = {**data, "name": "Resume Name"}
    resume.save(data)


def test_attachment_name_uses_settings_name_with_saved_resume(fresh, monkeypatch):
    monkeypatch.setattr(store, "get_settings", lambda: {"sender_name": "Zoe Park"})
    _save_resume(fresh)
    monkeypatch.setattr(resume, "render_track_pdf", lambda track, data=None: b"%PDF")
    data, name = sender._resume_attachment({"job_id": None})
    assert name == "Zoe_Park_Resume.pdf" and not name.startswith("_")


def test_download_name_uses_settings_name(fresh, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(store, "get_settings", lambda: {"sender_name": "Zoe Park"})
    _save_resume(fresh)
    monkeypatch.setattr(resume, "render_track_pdf", lambda track, data=None: b"%PDF")
    r = TestClient(main.app).get("/resume/dev.pdf")
    assert r.status_code == 200
    assert "Zoe_Park_Resume_dev.pdf" in r.headers["content-disposition"]


def test_attachment_name_falls_back_to_resume_name(fresh, monkeypatch):
    monkeypatch.setattr(store, "get_settings", lambda: {})
    _save_resume(fresh)
    monkeypatch.setattr(resume, "render_track_pdf", lambda track, data=None: b"%PDF")
    _, name = sender._resume_attachment({"job_id": None})
    assert name == "Resume_Name_Resume.pdf"


def test_linkedin_drafting_skipped_without_profile(fresh, monkeypatch):
    from app import linkedin_outreach as outreach
    monkeypatch.setattr(store, "get_settings", lambda: {})
    monkeypatch.setattr(outreach, "load_queue",
                        lambda: (_ for _ in ()).throw(AssertionError("must not draft")))
    logs = []
    assert outreach.draft_messages(log=logs.append) is None
    assert any("profile" in m for m in logs)


def test_settings_page_marks_required_fields_without_profile(fresh):
    from fastapi.testclient import TestClient
    from app import main
    html = TestClient(main.app).get("/settings").text
    assert "Your name (required)" in html and "Extra background (required)" in html
    assert ".doc," not in html and "DeepSeek" not in html


def test_resume_page_says_template_is_not_saved(fresh):
    from fastapi.testclient import TestClient
    from app import main
    assert "Empty template, not saved yet" in TestClient(main.app).get("/resume").text
